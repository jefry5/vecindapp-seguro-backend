# Modelo de datos y migraciones

## Estado

**Definido y autorizado.** Basado en la especificación oficial `ME-ContratosAPI.pdf` (Edición 1.3) y la decisión registrada en `docs/decisiones.md`:
- **Motor:** PostgreSQL (Supabase) con fallback SQLite en memoria para tests unitarios.
- **ORM:** SQLAlchemy 2.0 (`Mapped[...]`, `mapped_column[...]`, estricto en tipos).
- **Driver:** `psycopg` (v3).
- **Migraciones:** Alembic.

## Entidades Principales (Incrementos I1 a I4)

### 1. Acceso y Contexto (I1)
- **`accounts`**:
  - `id`: UUID / string primario (`usr-...`).
  - `name`: string, obligatorio.
  - `email`: string normalizado, único.
  - `phone`: string opcional / obligatorio según rol.
  - `password_hash`: string con hash bcrypt.
  - `role`: string enum (`negocio`, `autoridad`).
  - `status`: string enum (`active`, `pending_email_verification`, `disabled`).
  - `email_verified_at`: timestamp UTC nullable (null en registro móvil directo; timestamp en web completado).
  - `scope_label`: string nullable (institución de la autoridad).
  - `created_at`, `updated_at`: timestamps UTC.

- **`memberships` / `scopes`**:
  - `id`: UUID.
  - `account_id`: foreign key a `accounts.id`.
  - `business_ids`: array de UUID / strings o tabla intermedia de relación.
  - `institution_id`: string nullable.
  - `region_ids`: array de strings (ámbitos institucionales).

- **`preferences`**:
  - `account_id`: primary key, foreign key a `accounts.id`.
  - `hide_details`: booleano (default false).
  - `sound`: booleano (default true).
  - `vibration`: booleano (default true).

- **`invitations`**:
  - `id`: UUID.
  - `code`: string único obligatorio.
  - `token`: hash / token opaco de validación.
  - `institution_id`: string obligatorio.
  - `role`: `autoridad`.
  - `usage_limit`: entero.
  - `used_count`: entero.
  - `expires_at`: timestamp UTC.

- **`email_challenges`** (exclusivo registro web):
  - `challenge_id`: string único (`ch-web-...`).
  - `email`: string.
  - `code`: string (6 dígitos).
  - `attempts`: entero.
  - `status`: `pending` | `verified` | `expired`.
  - `expires_at`: timestamp UTC.

- **`businesses`**:
  - `id`: UUID / string primario (`biz-...`).
  - `owner_account_id`: foreign key a `accounts.id`.
  - `name`: string obligatorio.
  - `category`: string obligatorio (`Bodega`, `Farmacia`, etc.).
  - `ruc`: string nullable (opcional).
  - `latitude`: numeric / float nullable (-90 a 90).
  - `longitude`: numeric / float nullable (-180 a 180).
  - `location_verified_at`: timestamp UTC nullable.
  - `address_label`: string nullable.
  - `version`: entero positivo (control de concurrencia optimista).
  - `created_at`, `updated_at`: timestamps UTC.

- **`devices`**:
  - `id`: UUID / string primario (`dev-...`).
  - `business_id`: foreign key a `businesses.id`.
  - `name`: string obligatorio.
  - `status`: `online` | `offline` | `unknown`.
  - `last_status_at`: timestamp UTC nullable.

- **`cameras`**:
  - `id`: UUID / string primario (`cam-...`).
  - `business_id`: foreign key a `businesses.id`.
  - `device_id`: foreign key a `devices.id`.
  - `name`: string obligatorio.
  - `equipment_type`: `ip` | `dvr` | `nvr`.
  - `channel`: string nullable.
  - `zone`: string obligatorio.
  - `monitoring_status`: `pending` | `monitored` | `offline` | `unknown`.
  - `last_activity_at`: timestamp UTC nullable.

### 2. Detección, Evidencia e Incidencias (I2)
- **`events`**:
  - `id`: UUID / string primario (`evt-...`).
  - `business_id`: foreign key a `businesses.id`.
  - `camera_id`: foreign key a `cameras.id`.
  - `producer_event_id`: string (identificador estable de detección emitido por el modelo).
  - `occurred_at`: timestamp UTC de detección.
  - `type`: string (`possible_robbery`, `possible_multiple_robbery`, etc.).
  - `severity`: string (`high`, `medium`, `low`).
  - `review_status`: string (`pending`, `confirmed`, `dismissed`).
  - `activity_status`: string (`active`, `expired`).
  - `version`: entero positivo (control de concurrencia optimista).
  - `received_at`: timestamp UTC de ingesta.
  - Restricción única: `(business_id, camera_id, producer_event_id)` para garantizar idempotencia.

- **`evidences`**:
  - `id`: UUID / string primario (`evi-...`).
  - `event_id`: foreign key a `events.id`.
  - `resource_url`: string HTTPS durable (ej. en Cloudinary / S3). No caduca.
  - `status`: `available` | `processing` | `unavailable`.
  - `media_type`: string MIME (ej. `video/mp4`).
  - `duration_ms`: entero nullable (duración real en ms).

### 3. Decisiones de Autoridad (I3)
- **`decisions`**:
  - `id`: UUID / string primario (`dec-...`).
  - `event_id`: foreign key a `events.id`.
  - `outcome`: `confirmed` | `dismissed`.
  - `actor_id`: foreign key a `accounts.id` (autoridad).
  - `actor_name`: string.
  - `reason`: string nullable (obligatorio cuando `outcome = 'dismissed'`).
  - `observation`: texto opcional.
  - `decided_at`: timestamp UTC.
  - Restricción única en `event_id`: primera decisión válida gana.

- **`event_activities`** (auditoría / historial):
  - `id`: UUID.
  - `event_id`: foreign key a `events.id`.
  - `kind`: `detection_received` | `decision_recorded` | `correction_recorded`.
  - `occurred_at`: timestamp UTC.
  - `actor_name`: string nullable.
  - `observation`: texto nullable.

### 4. Avisos, Notificaciones y Lectura (I4)
- **`deliveries`**:
  - `id`: UUID.
  - `event_id`: foreign key a `events.id`.
  - `recipient_id`: foreign key a `accounts.id`.
  - `revision`: entero.
  - `channel`: string (`mobile_push`, `web_push`).
  - `status`: `pending` | `accepted` | `delivered` | `failed`.
  - `last_error`: string nullable.
  - `acknowledged_at`: timestamp UTC nullable (momento exacto de "Entendido").

- **`device_subscriptions`**:
  - `installation_id`: string primario.
  - `account_id`: foreign key a `accounts.id`.
  - `channel`: string (`mobile_push`, `web_push`).
  - `token`: texto opaco del proveedor push.
  - `status`: `active` | `disabled`.

## Reglas Obligatorias de Persistencia
1. **Separación de etapas:** Las tablas y columnas de detección, decisión, entrega y lectura son totalmente independientes.
2. **Evidencias:** Solo se almacena `resource_url` + metadatos. Nunca archivos binarios ni URLs temporales caducables.
3. **Concurrencia:** La columna `version` de `businesses` y `events` previene condiciones de carrera con comprobación atómica.
4. **Idempotencia:** Toda operación con `Idempotency-Key` o reintento de creación/decisión evita duplicidad mediante índices únicos.
