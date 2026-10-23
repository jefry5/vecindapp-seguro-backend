-- ============================================================================
-- VecindApp Seguro — tabla de eventos de deteccion
--
-- Pegar en Supabase: panel del proyecto > SQL Editor > New query > Run.
--
-- Registra UNICAMENTE lo que el modelo detecto. La decision de la autoridad,
-- la entrega de la notificacion y la lectura son estados distintos y viven en
-- otras tablas: no se mezclan aqui.
-- ============================================================================

create table if not exists public.eventos (
  id              uuid         primary key default gen_random_uuid(),

  -- de cual de los videos simulados salio (1..5 de videos_cloudinary.json)
  video_id        int,

  -- nivel de la alerta
  tipo            text         not null,

  -- cuando ocurrio (UTC) y en que segundo del video
  detectado_en    timestamptz  not null,
  segundo_video   numeric(8,2) not null,

  -- contexto de la escena
  personas        int,
  senales         text[],
  confianza       numeric(5,4),

  -- el clip en Cloudinary: esto es lo que leera el endpoint de consulta
  clip_public_id  text,
  clip_url        text,

  -- cuando se inserto la fila (distinto de detectado_en)
  creado_en       timestamptz  not null default now(),

  constraint eventos_tipo_valido
    check (tipo in ('posible_atraco', 'atraco_altamente_probable')),

  constraint eventos_senales_validas
    check (senales <@ array['arma', 'apuntar', 'en_suelo']::text[])
);

-- ----------------------------------------------------------------------------
-- Indices
-- ----------------------------------------------------------------------------

-- Repetir el disparador sobre el mismo video no duplica eventos.
create unique index if not exists eventos_sin_duplicados
  on public.eventos (video_id, segundo_video, tipo);

-- El endpoint de consulta listara por recencia.
create index if not exists eventos_por_fecha
  on public.eventos (detectado_en desc);

-- ----------------------------------------------------------------------------
-- Seguridad
--
-- El proceso del modelo escribe con la clave `service_role`, que se salta RLS.
-- Se activa igualmente para que la tabla NO quede abierta cuando el endpoint
-- de consulta use la clave `anon`. Las politicas de lectura las define quien
-- construya ese endpoint.
-- ----------------------------------------------------------------------------

alter table public.eventos enable row level security;

-- ----------------------------------------------------------------------------
-- Documentacion (Supabase la muestra en el editor de tablas)
-- ----------------------------------------------------------------------------

comment on table public.eventos is
  'Eventos de deteccion emitidos por el modelo de VecindApp. Solo deteccion: '
  'la decision de la autoridad y la lectura se registran aparte.';

comment on column public.eventos.video_id is
  'Numero del video simulado (1..5 en videos_cloudinary.json). Nulo si la '
  'fuente fue una URL o una ruta directa.';

comment on column public.eventos.tipo is
  'posible_atraco | atraco_altamente_probable. Es el campo fiable: medido '
  'sobre 12 videos con arma y 14 normales en camara frontal, el nivel alto '
  'tiene 100 % de precision y el bajo 73 %.';

comment on column public.eventos.segundo_video is
  'Segundo del video en que se disparo la alerta.';

comment on column public.eventos.personas is
  'Maximo de personas detectadas en la ventana de decision (5 s).';

comment on column public.eventos.senales is
  'Que lo disparo: arma, apuntar, en_suelo. Dos o mas senales significan que '
  'sistemas independientes coincidieron, y vale mas que la confianza.';

comment on column public.eventos.confianza is
  'Pico de confianza del detector de armas, 0 a 1. NO ES UNA PROBABILIDAD DE '
  'ROBO y no debe presentarse como "% de atraco": medido, las falsas alarmas '
  'marcan 53-57 % y cinco de ocho atracos reales marcan menos. Sirve para '
  'depurar, no para decidir.';

comment on column public.eventos.clip_public_id is
  'Identificador del clip en Cloudinary, tal como lo devuelve la subida.';

comment on column public.eventos.clip_url is
  'URL HTTPS del clip, lista para reproducir.';

comment on column public.eventos.creado_en is
  'Momento de la insercion. Comparado con detectado_en revela retrasos.';
