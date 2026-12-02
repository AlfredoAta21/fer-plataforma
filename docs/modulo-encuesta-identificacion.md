# TS-2.7 · Sección A del cuestionario de identificación

Estudio FER. Adaptación técnica del 28 de noviembre de 2026 conforme a la Sección A de la actividad 2.4. La revisión metodológica final del instrumento y del consentimiento está pendiente.

## Formulario y consentimiento

El flujo pasa por bienvenida, consentimiento, **Información del participante** y preparación. Mantiene el logotipo, Inter, los colores y la distribución de la referencia activa en `design-reference/prototipo-web/index.html`, `css/styles.css` y `css/propuesta.css`.

| Dato | Comportamiento |
| --- | --- |
| Código pseudónimo | FastAPI lo asigna al confirmar el formulario. Antes del envío se indica que se asignará automáticamente. Preparación confirma el valor y, al volver a identificación, se muestra como salida de solo lectura. |
| Edad | Obligatoria, en años cumplidos, con enteros de 1 a 130. El valor 130 es el límite provisional de plausibilidad del prototipo. |
| Género | Una opción entre Femenino, Masculino, No binario, Otro y Prefiero no responder. Se puede dejar sin respuesta. Otro usa la categoría indicada en el instrumento. |

React y FastAPI validan edad y género. El consentimiento provisional `piloto-2026-11-28-r2` explica qué datos se guardan e informa que contestar género es opcional. Conserva las opciones **No participar** y **Retirar consentimiento y salir**. La cámara requiere el botón **Verificar cámara** y permiso del navegador. La vista previa de preparación permanece en el equipo.

## SQLite y endpoints

- **Datos por sesión.** `participant` guarda el identificador y el código único. `study_session` enlaza al participante y guarda la edad (`age`), el género (`gender`), la aceptación en UTC (`consented_at`), su versión, `registration_id` y las fechas de inicio y cierre. `NULL` en `gender` indica falta de respuesta. `Prefiero no responder` se guarda como categoría explícita. Una sesión posterior conserva sus propias respuestas.
- **Migración.** SQLite añade `age` y `gender` como columnas que admiten nulos y crea `participant_code_sequence` y `study_invitation`. Las edades y los géneros históricos quedan en `NULL`. Se conservaron las versiones del consentimiento, los códigos, las fechas, los contadores y los vínculos existentes en la prueba de migración. Al recuperar una sesión confirmada del formulario anterior, se muestra su código histórico y su versión de la información de consentimiento.
- **Secuencia.** El asignador parte del mayor número de un código histórico con el formato `P-` seguido de dígitos. En una base vacía genera `P-001` y sigue en orden. Conserva el contador en SQLite incluso si más adelante se elimina un registro. A partir de `P-999` continúa con `P-1000`. SQLite adquiere el bloqueo de escritura antes de asignar el número y confirma el contador, el participante y la sesión en la misma transacción. Los índices únicos protegen el código y `registration_id`.
- **Registro.** `POST /api/sessions/registration` recibe `registration_id`, `age`, `gender` opcional, `consent` y `consent_version`. Devuelve sesión, código y respuestas guardadas. Si recibe el mismo identificador y las mismas respuestas, devuelve el registro anterior. Un cambio de edad o género con un identificador ya utilizado devuelve `409`.
- **Recuperación.** `GET /api/sessions/registration` consulta la sesión usando `X-Registration-Id` y devuelve una respuesta con `Cache-Control: no-store`. La pestaña conserva solo el identificador aleatorio en `sessionStorage`. Volver conserva el borrador en memoria. Una recarga antes del primer envío vuelve a pedir las respuestas. Una recarga posterior recupera la sesión confirmada y mantiene la cámara apagada. Cerrar la pestaña libera la cámara. El cierre del registro se confirma con el botón del flujo.
- **Sesiones técnicas.** `POST /api/sessions` conserva el registro técnico con código manual, por ejemplo `TEST-001`. La ruta reserva `P-` con sufijo numérico para el estudio y bloquea los códigos reconocidos de participantes anteriores. Un reintento exacto de un registro histórico previamente confirmado sigue devolviendo la sesión anterior.
- **Sesiones posteriores.** El investigador genera desde la terminal una invitación vinculada a un participante existente. El enlace autoriza un solo registro. El participante vuelve a dar su consentimiento y contesta el formulario. Al guardar, SQLite consume la invitación y crea otra sesión con el mismo participante. Un nuevo recorrido abierto sin invitación crea otro participante y recibe el siguiente código.

## Criterios de aceptación

| Criterio | Verificación |
| --- | --- |
| Edad y género del instrumento | Cubierto. Se probaron los límites de edad, vacío, negativos, decimales, valores ajenos a la lista, las cinco opciones de género y el caso sin respuesta. |
| Secuencia, unicidad y transacción | Cubierto. Se probaron solicitudes simultáneas, códigos históricos, crecimiento a cuatro dígitos, eliminación sintética y retroceso completo tras un fallo de guardado. |
| Identidad, sesión e historia | Cubierto. Se comprobaron consentimiento, vínculo en SQLite, distinción entre `NULL` y `Prefiero no responder`, migración y respuestas independientes en una sesión autorizada posterior. |
| Navegación, duplicados y recuperación | Cubierto. Se probaron el rechazo, el borrador al volver, el doble envío, la pérdida de respuesta, la recarga y el acceso a preparación. |
| Interfaz y regresión | Cubierto en escritorio y móvil en Edge. El panel técnico prepara los dos modelos y conserva el envío pareado con video sintético. |
| Revisión metodológica y prueba física | Pendiente. Revisar el consentimiento y el instrumento, confirmar el criterio para autorizar nuevas sesiones y verificar la cámara física en una prueba autorizada. |

## Pruebas ejecutadas

Las pruebas usaron SQLite temporal, respuestas ficticias y video sintético. El frontend se comunicó con FastAPI a través del proxy local de Vite. Los modelos usaron los pesos locales disponibles.

| Prueba | Resultado |
| --- | --- |
| `python -m pytest -q` con `.venv-backend` | 18 pruebas pasaron. Se cubrieron los límites y categorías, la migración, concurrencia, reintentos, invitaciones y un fallo provocado después de asignar el código. |
| `npm.cmd --prefix frontend test` | 10 pruebas pasaron en Edge. Incluyen el consentimiento histórico, el registro en escritorio y móvil, la recuperación tras perder la respuesta y la regresión de captura sintética en el panel técnico. |
| `npm.cmd --prefix frontend run build` | TypeScript y la compilación de producción de Vite finalizaron correctamente. |
| Invitación desde terminal y Edge | Se generó una invitación real en SQLite temporal. El navegador registró otra sesión para el mismo código y el primer registro mantuvo sus respuestas. |
| `python -m tests.fer_probe` y `python -m tests.stage2_probe` | Ambos diagnósticos finalizaron. Los dos workers procesaron la misma imagen sintética y coincidieron en los casos de cero, uno y múltiples rostros. |

La consulta a SQLite verificó 14 sesiones de participante con 14 identificadores de registro distintos. Las sesiones técnicas tenían edad y género nulos. Hubo cero fotogramas de participante y cero referencias inválidas. Los comandos de las suites están en el [README](../README.md#pruebas).

## Archivos modificados

| Área | Archivos |
| --- | --- |
| Formulario y cliente HTTP | `frontend/src/ParticipantFlow.tsx`, `frontend/src/captureApi.ts`, `frontend/src/styles.css` |
| API, esquema y SQLite | `backend/app/api/capture.py`, `backend/app/schemas/capture.py`, `backend/app/models/__init__.py`, `backend/app/database/sqlite.py` |
| Secuencia y comando de invitación | `backend/app/services/registration.py` |
| Pruebas | `tests/test_registration.py`, `tests/test_backend.py`, `tests/frontend.test.mjs` |
| Documentación y evidencia | `README.md`, `.gitignore`, `docs/modulo-encuesta-identificacion.md`, `docs/capturas-modulo-encuesta-identificacion/` |

## Capturas con datos ficticios

Edge con ventanas de 1366 × 900 y 390 × 844. Las edades y selecciones son ficticias. La cámara está apagada en preparación.

| Pantalla | Escritorio | Móvil |
| --- | --- | --- |
| Bienvenida | [Captura](capturas-modulo-encuesta-identificacion/escritorio/01-bienvenida.png) | [Captura](capturas-modulo-encuesta-identificacion/movil/01-bienvenida.png) |
| Consentimiento actualizado | [Captura](capturas-modulo-encuesta-identificacion/escritorio/02-consentimiento.png) | [Captura](capturas-modulo-encuesta-identificacion/movil/02-consentimiento.png) |
| Información del participante | [Captura](capturas-modulo-encuesta-identificacion/escritorio/03-identificacion.png) | [Captura](capturas-modulo-encuesta-identificacion/movil/03-identificacion.png) |
| Preparación y confirmación | [Captura](capturas-modulo-encuesta-identificacion/escritorio/04-preparacion.png) | [Captura](capturas-modulo-encuesta-identificacion/movil/04-preparacion.png) |
| Código asignado en modo de solo lectura | [Captura](capturas-modulo-encuesta-identificacion/escritorio/05-identificacion-registrada.png) | [Captura](capturas-modulo-encuesta-identificacion/movil/05-identificacion-registrada.png) |

## Prueba manual

Usa una base temporal con esta variable de entorno. Si FastAPI ya está abierto con la versión anterior, reinícialo para cargar el endpoint y la migración en la base de prueba.

```powershell
$pruebaTS27 = Join-Path $env:TEMP ('fer-ts27-' + [guid]::NewGuid() + '.sqlite3')
$pruebaTS27
$env:FER_DB_PATH = $pruebaTS27
.\.venv-backend\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

En otra terminal, ejecuta `npm.cmd --prefix frontend run dev` y abre [Estudio FER](http://127.0.0.1:5173/).

1. Pulsa **Comenzar** y comprueba que el consentimiento menciona edad y género opcional. Pulsa **No participar** y verifica el regreso a bienvenida.
2. Comienza de nuevo y acepta. Prueba **Continuar** con la edad vacía y luego con `18.5` o `131`. Comprueba el mensaje del formulario. Introduce `28`, deja el género sin responder y pulsa **Continuar**. En una base vacía aparecerá `P-001` en preparación.
3. Recarga en la misma pestaña. Comprueba que se muestra el mismo código y que la cámara sigue apagada. Pulsa **Volver** y verifica el código de solo lectura y la edad guardada. Cierra la sesión desde preparación o desde consentimiento.
4. Haz un nuevo recorrido con una edad ficticia y la opción **Prefiero no responder**. Comprueba que recibe `P-002`. Completa y cierra la sesión.
5. Para probar una sesión adicional del primer participante, ejecuta el comando de investigador de abajo con la ruta de la **misma base temporal**. Abre el enlace que imprime, vuelve a aceptar y registra `29` y **Otro**. Comprueba que conserva `P-001` y que recibe una sesión nueva.

```powershell
.\.venv-backend\Scripts\python.exe -m backend.app.services.registration --database 'RUTA_DE_LA_BASE_TEMPORAL' P-001
```

Para regenerar las capturas con FastAPI temporal y Vite en ejecución, usa los siguientes comandos desde la raíz.

```powershell
$env:FER_TS27_SCREENSHOTS = '1'
node --test --test-name-pattern 'four participant screens' tests/frontend.test.mjs
Remove-Item Env:FER_TS27_SCREENSHOTS
```
