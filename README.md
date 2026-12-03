# Nexo Acceso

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

Los secretos no deben almacenarse en el repositorio. Nexo Acceso no accede a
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
  "plate": "AB 123 CD",
  "valid": true,
  "confidence": 0.9876
}
```

`read_id` es la clave de idempotencia. `plate` se normaliza a mayusculas,
eliminando espacios y separadores. Los eventos rechazados no registran la
patente ni credenciales.

## CRUD de patentes, actuadores y reglas

- `/api/plates/` administra la whitelist. Las patentes se normalizan a
  mayusculas y eliminan espacios y separadores.
- `/api/actuators/` administra actuadores Tasmota y sus acciones configurables.
  `password` se cifra en reposo y no se devuelve en respuestas.
- `/api/rules/` relaciona una patente, un actuador y una accion, con un umbral
  minimo de confianza configurable.
- `/api/actuators/actions/` ofrece CRUD independiente de las acciones Tasmota,
  y permite crear acciones sin asignar un actuador para vincularlas despues.
  La pagina `/api/actuators/` incluye un boton para abrir este CRUD.

Las IP de actuadores deben pertenecer a una red privada o local. La accion
seleccionada debe pertenecer al actuador indicado.

## Outbox y worker

Las detecciones aceptadas que cumplen una regla crean una entrada durable en
PostgreSQL. El endpoint no ejecuta llamadas HTTP directamente. Para procesar
las entradas pendientes sin activar hardware desde las pruebas:

```powershell
python manage.py process_outbox --limit 100
```

Cada entrada tiene estado pendiente, procesando, enviada o fallida. El worker
usa un timeout de 3 segundos y no repite automaticamente comandos no
idempotentes ante fallos de red. Las auditorias identifican la lectura y la
regla evaluada, pero no contienen la patente completa ni credenciales.
