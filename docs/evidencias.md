# Evidencias (imágenes y videos)

## Estado

Proveedor **sin definir** (S3, Cloudflare R2 u otro). No hay SDK instalado ni
código de almacenamiento. Nada en la API sube, sirve ni firma archivos.

## Reglas

- Los archivos se guardan en un **servicio externo dedicado a multimedia**.
  Nunca en la base de datos ni en el sistema de archivos del servidor como
  almacenamiento definitivo.
- La base de datos guarda la **referencia persistente** del recurso (por
  ejemplo, bucket + clave del objeto) y sus **metadatos**: tipo, tamaño,
  duración, huella, fecha, incidencia y cámara. Nunca el binario.
- **Referencia persistente ≠ URL firmada.** La URL firmada es temporal, se
  genera al consultar y no se guarda como única referencia. Si caduca, se
  vuelve a generar a partir de la referencia.
- **Las evidencias requieren autorización.** Tener una URL no implica que el
  recurso sea público. El bucket es privado y el servidor decide quién puede
  obtener una URL firmada.
- Los **negocios cercanos no reciben clips** (ver
  [reglas-producto.md](reglas-producto.md)).
- No se registran URLs firmadas en los logs.
- La integración vive en `src/vecindapp/integrations/` y se separa de la
  lógica de aplicación. `services/` trabaja con referencias, no con el SDK del
  proveedor, para poder cambiar de proveedor.
- En el repositorio **no** se suben evidencias reales, datasets, clips de
  prueba ni pesos. `.gitignore` los excluye.

## Pendiente

- Elegir proveedor, región y política de retención.
- Definir el formato de la referencia persistente y los metadatos (junto con
  [datos.md](datos.md)).
- Definir cómo sube el agente del modelo sus clips: hoy `evidence_url` es una
  ruta local (ver [modelo.md](modelo.md)).
