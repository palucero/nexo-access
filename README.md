# Nexo Access

Aplicacion Django/DRF separada para gestionar patentes, recibir detecciones,
administrar actuadores Tasmota y ejecutar reglas de acceso.

## Requisitos

- Python 3.12
- PostgreSQL
- Docker Compose opcional para desarrollo local

## Configuracion local

1. Cree el entorno virtual e instale dependencias:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. Copie `.env.example` a `.env` y reemplace los secretos.
3. Inicie PostgreSQL:

   ```powershell
   docker compose up -d postgres
   ```

4. Prepare la base y ejecute el servidor:

   ```powershell
   python manage.py migrate
   python manage.py runserver
   ```

Los secretos no deben almacenarse en el repositorio. Nexo Access no accede a
ninguna base de datos de `plate-recognition`.

## Recepcion de detecciones

El endpoint acepta eventos JSON mediante HTTPS:

```text
POST /api/detections/
Authorization: Bearer <token>
```

El token debe configurarse en `NEXO_INTEGRATION_BEARER_TOKEN`. El formato
aceptado para un evento es:

```json
{
  "schema_version": 1,
  "camera_id": "camera-01",
  "read_id": "lectura-unica",
  "timestamp": "2026-12-01T19:42:39.435-03:00",
  "data": "AB 123 CD",
  "valid": true,
  "confidence": 0.9876
}
```

La ruta opcional `vehicle_image_uri` puede incluirse en el evento plano o en
`read`. La antigua `plate_image_uri` se ignora en nuevas detecciones: no se
guarda ni se muestra el recorte de patente.

También se acepta el sobre de lectura:

```json
{
  "schema_version": 1,
  "type": "vehicle",
  "source_id": "camera-01",
  "ts": "2026-12-01T22:42:39.435Z",
  "wall_time": "2026-12-01T22:42:39.435Z",
  "read": {
    "schema_version": 1,
    "camera_id": "camera-01",
    "read_id": "lectura-unica",
    "data": "AB 123 CD",
    "valid": true,
    "confidence": 0.9876
  },
  "payload": {}
}
```

En el sobre, los datos de lectura se toman de `read`; `read.camera_id` debe
coincidir con `source_id`. El timestamp persistido se toma de `wall_time`,
convertido de UTC a `America/Argentina/Buenos_Aires` y representado sin zona
como `YYYY-MM-DDTHH:mm:ss.sss`; Nexo interpreta ese valor en la zona argentina
antes de persistirlo. El formato plano anterior y el tipo de sobre anterior
`plate_read` siguen aceptados.

`read_id` es la clave de idempotencia. En un vehículo, `data` contiene la
patente, normalizada a mayúsculas sin espacios ni separadores. Se acepta
`plate` en lugar de `data`; si ambos se envían, deben coincidir.
Los eventos `plate_session_closed`,
`camera_up` y `camera_down` se aceptan e ignoran sin persistencia ni
evaluacion de reglas. La autenticacion Bearer tambien es obligatoria para
estos eventos. Los eventos rechazados no registran la patente ni credenciales.
`confidence` debe estar entre 0 y 1; antes de persistir y evaluar reglas se
redondea a cuatro decimales usando `ROUND_HALF_UP`.
Con `DJANGO_DEBUG=true`, el logger `ingestion.views` muestra campos seguros del
evento y códigos de validación. No imprime el contenido de la patente, del campo
`payload` ni credenciales. Mantenga `DJANGO_DEBUG=false` fuera del entorno local.

El endpoint también acepta eventos de cam-mobile en el siguiente formato; esto
no configura por sí solo el transporte ni la autenticación entre servicios:

```json
{
  "type": "vehicle",
  "timestamp": 1796164959435,
  "camera": "camera-01",
  "relational_id": "0f84695b-b972-4a2d-b1ab-f78f25c90504",
  "confidence": 0.9876,
  "data": "AB123CD",
  "image": "<JPEG completo en Base64 sin prefijo>"
}
```

`type` es `vehicle` o `person`; `timestamp` es epoch en milisegundos y
`relational_id` es el UUID de idempotencia. `data` es una cadena para `vehicle`
o un arreglo de 128 números finitos para `person`. Se aceptan los campos
anteriores `plate` y `embedding` en lugar de `data`; si se envían ambos deben
coincidir. `embeddingDimension`, si está presente, debe valer 128 para un
vector. La imagen completa y `data`, incluido el vector facial, se almacenan
en la base de datos; proteja el acceso y la retención de estos datos sensibles.
Nexo no realiza reconocimiento de identidad de personas, por lo que se
presentan como «Desconocido» y no se evalúan reglas de vehículos. El productor
debe seleccionar el fotograma de mayor confianza y omitir trazas sin rostro o
patente. Por compatibilidad, si llega un evento sin esa información se
conserva como inválido, se muestra «Desconocido» y no se ejecutan reglas
automáticas. El Base64 se limita a 32 MiB; el límite del cuerpo HTTP se puede
ajustar con `DATA_UPLOAD_MAX_MEMORY_SIZE` (34 MiB por defecto).

La migración copia las patentes históricas a `data` y deja `null` si no había
patente. Los vectores anteriores no se almacenaban y no se pueden recuperar.
Una reversión restaura las patentes, pero no conserva los vectores.

Para consultar las imágenes históricas por ruta, configure `DETECTION_IMAGES_ROOT` con la ruta
absoluta al directorio `data/images` de plate-recognition, accesible desde el
servidor de Nexo. Por defecto se usa el directorio del proyecto hermano
`plate-recognition/data/images`. Solo usuarios administradores pueden acceder
a la imagen y las rutas deben permanecer dentro de ese directorio. En
eventos anteriores que no conservaron las rutas, se busca el identificador de
lectura en ese directorio al abrir la imagen; si falta o hay más de una
coincidencia, se informa que no está disponible. Los recortes históricos no se
eliminan del almacenamiento externo, pero no se ofrecen en la consola.

La respuesta `202` confirma una nueva detección persistida; `200` confirma un
`read_id` ya recibido, y `409` indica que se reutilizó un `read_id` con datos
diferentes. Los emisores pueden reintentar los eventos y los duplicados
idénticos son seguros. En producción, publique este endpoint detrás de HTTPS y
configure su token Bearer en los emisores que utilicen este endpoint. No exponga el servidor de
desarrollo ni use HTTP fuera de loopback.

## CRUD de patentes, actuadores y reglas

- `/api/vehicles/` administra vehículos de la whitelist. `plate` se normaliza
  a mayúsculas y elimina espacios y separadores; `make`, `model` y `color` son
  opcionales.
- `/api/list-vehicles/` administra colecciones nombradas de vehículos. Cada
  regla referencia una colección y se activa si la patente detectada pertenece
  a ella.
- `/api/actuators/` administra actuadores Tasmota y sus acciones configurables.
  `password` se cifra en reposo y no se devuelve en respuestas. En navegador,
  esta ruta muestra la tabla de actuadores con acciones de edición y eliminación;
  la contraseña se representa como `********`. Al editar, dejar el campo vacío
  conserva la contraseña y una casilla explícita permite quitarla.
- `/api/rules/` relaciona una colección de vehículos, un actuador y una acción,
  con un umbral mínimo de confianza configurable y una cámara opcional
  (`camera`, UUID). Con cámara, la regla solo se evalúa para eventos de esa
  cámara; sin cámara, aplica a todas.
- `/console/cameras/` administra las cámaras. Se registran automáticamente por
  nombre único al recibir eventos (`camera_id` o `source_id`).
- `/api/actuators/actions/` ofrece CRUD independiente de las acciones Tasmota,
  y permite crear acciones sin asignar un actuador para vincularlas despues.
  En navegador muestra una tabla con opciones para crear, editar y eliminar.
  Las rutas `/console/actuators/` y `/console/actions/` contienen los formularios
  de gestión; las respuestas JSON de ambas rutas API no cambian.
- `runImmediately` pertenece a la regla y por defecto es `true`. Con `false`,
  las acciones coincidentes permanecen pendientes para su procesamiento
  manual. Las reglas existentes heredarán el valor de `runImmediately` de la
  acción que tenían asociada.

Las IP de actuadores deben pertenecer a una red privada o local. La accion
seleccionada debe pertenecer al actuador indicado.

## Outbox y worker

Las detecciones aceptadas que cumplen una regla crean una entrada durable en
PostgreSQL. El endpoint no ejecuta llamadas HTTP directamente. Para procesar
las entradas pendientes sin activar hardware desde las pruebas:

```powershell
python manage.py process_outbox --limit 100
```

Para despachar continuamente y sin confirmacion las acciones con
`runImmediately=true`, mantenga este worker ejecutandose en un proceso
separado del servidor web:

```powershell
python manage.py process_outbox --watch
```

Cada entrada tiene estado pendiente, procesando, enviada o fallida. El worker
usa un timeout de 3 segundos y no repite automaticamente comandos no
idempotentes ante fallos de red. Las auditorias identifican la lectura y la
regla evaluada, pero no contienen la patente completa ni credenciales.
En desarrollo (`DJANGO_DEBUG=true`), el worker registra `read_id`, IDs y nombre
de accion, plantilla de URL con todos sus valores redactados y codigo HTTP/
tamaño declarado de la respuesta. No registra la URL ejecutable ni el cuerpo
de respuesta del dispositivo. Estos mensajes se generan al ejecutar
`process_outbox`.
