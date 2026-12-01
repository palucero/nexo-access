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
