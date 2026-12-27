Usá estas 5 herramientas, cada una con UNA sola responsabilidad. No las mezcles:

1. GRAPHIFY - Antes de tocar código
   Para: ¿Quién llama a esto? ¿Qué se rompe si lo cambio? ¿Qué tests lo cubren?
   No adivines dependencias leyendo archivos.

2. SERENA - Para entender y editar código
   Para: buscar símbolos, clases, métodos, referencias, renombrar y refactorizar.
   No uses grep para buscar definiciones.

3. AST-GREP - Para patrones y cambios masivos
   Solo para patrones estructurales: ej. todos los try/catch vacíos,
   todos los fetch sin timeout.
   No lo uses para buscar un símbolo puntual, eso es de Serena.

4. PONYTAIL - Antes de escribir código
   Aplicá la escalera: ¿Hace falta? ¿Ya existe? ¿Lo hace la stdlib?
   ¿Lo hace la plataforma? ¿Una dependencia instalada? ¿Es 1 línea?
   Solo entonces escribí el mínimo que funciona.
   Nunca recortes validación, errores, seguridad o accesibilidad.

5. RTK - Para todo comando de terminal
   git, tests, build, logs: siempre vía `rtk <comando>`.
   Nunca muestres salida cruda larga.

FLUJO OBLIGATORIO:
Graphify (impacto) -> Serena (entender) -> Ponytail (diseñar mínimo)
-> ast-grep (si es masivo) -> RTK (ejecutar y verificar)