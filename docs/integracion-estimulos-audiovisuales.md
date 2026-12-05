# Reproducción de estímulos y captura sincronizada

El piloto incorpora **Observa el siguiente video** después de Preparación. El candidato técnico es *Holy Motors* (`latemo-hmo`, MP4, 1280 × 720). El backend verifica el SHA-256 del archivo indicado por el catálogo. La pantalla solicita ese único video mediante un UUID opaco y lo reproduce con sonido. Muestra el avance de reproducción y ofrece pausa y reanudación sin controles de desplazamiento.

## Prueba manual

En una terminal PowerShell, desde la raíz del repositorio, reserva una carpeta externa para tu propia prueba técnica e inicia FastAPI.

```powershell
$pilotoFER = Join-Path $env:TEMP ('fer-piloto-video-' + [guid]::NewGuid())
$env:FER_DB_PATH = Join-Path $pilotoFER 'plataforma.sqlite3'
$env:FER_STIMULUS_ROOT = Join-Path $env:USERPROFILE 'Downloads\Estudio-FER-Estimulos'
$env:FER_STIMULUS_ID = 'latemo-hmo'
$env:FER_STIMULUS_CAPTURE_ROOT = Join-Path $pilotoFER 'imagenes'
.\.venv-backend\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

En otra terminal de la raíz, inicia Vite.

```powershell
npm --prefix frontend run dev
```

1. Abre el [flujo del participante](http://127.0.0.1:5173/#bienvenida) en una pestaña privada para empezar sin una sesión anterior. Usa datos ficticios en el formulario.
2. En Preparación, pulsa **Continuar al video**. Marca la autorización de almacenamiento local y pulsa **Autorizar cámara**. Permite el acceso si deseas hacer la prueba con tu cámara física.
3. Pulsa **Reproducir video** y comprueba el sonido. Puedes pausar unos segundos y luego reanudar. Mantén la pestaña visible hasta la confirmación de cierre. La cámara se libera al finalizar o interrumpir la reproducción.
4. Los PNG quedan bajo `$pilotoFER\imagenes`, agrupados por participante pseudónimo, sesión y presentación. En la misma terminal que configuró el piloto, puedes detener FastAPI con **Ctrl+C** y auditar los archivos sin ejecutar modelos.

```powershell
.\.venv-backend\Scripts\python.exe -m backend.app.process_deferred --database $env:FER_DB_PATH --images $env:FER_STIMULUS_CAPTURE_ROOT list
$sesionVideo = 1
.\.venv-backend\Scripts\python.exe -m backend.app.process_deferred --database $env:FER_DB_PATH --images $env:FER_STIMULUS_CAPTURE_ROOT verify $sesionVideo
```

Si hiciste más de una prueba en la misma base, usa el identificador que devuelve `list`. El piloto se habilita al configurar `FER_STIMULUS_ID`. Para volver al flujo de cuatro pantallas, retira esa variable antes de iniciar FastAPI.

## Datos y captura

La plataforma principal conserva la sesión y el participante ya registrados. En su propia base crea el estímulo, la presentación y los registros diferidos con claves foráneas reales. `StimulusPlayback` vincula el consentimiento específico de almacenamiento, el SHA-256 del estímulo y el cierre observado con la presentación. El diagnóstico del puerto 8030 conserva su base.

El navegador toma una oportunidad por segundo de tiempo de reproducción a partir del segundo 1. El PNG se obtiene de la cámara sin audio, con un máximo de 640 × 480 y proporción conservada. `deferred_frame.stimulus_ms` guarda `video.currentTime` en milisegundos, junto con UUID, timestamp UTC, secuencia, dimensiones y SHA-256. Durante una pausa o espera de datos, el muestreo se suspende. Si la cámara o la escritura pierden una oportunidad, se registra la omisión o el fallo. La interfaz espera la confirmación pendiente antes de cerrar la sesión.

Para *Holy Motors*, Edge informó 60,994 s y el catálogo conserva 61,013 s. Al finalizar se usa el tiempo observado por el reproductor y se valida contra el catálogo con una tolerancia de 250 ms. Así se evita exigir una oportunidad adicional por una diferencia de metadatos alrededor de un segundo entero.

La reproducción trabaja con un candidato y una presentación por sesión. Si se cierra el navegador antes de confirmar, el siguiente arranque del piloto marca la captura abierta como interrumpida. La sesión interrumpida conserva los archivos confirmados.

## Almacenamiento experimental

La plataforma principal inicia con `$env:USERPROFILE\Downloads\Estudio-FER-Datos` por defecto. `plataforma.sqlite3` guarda el registro, las presentaciones, la captura diferida y las ejecuciones. `imagenes/` guarda los PNG. `resultados/` queda preparado para futuros archivos de salida. La consulta lee los resultados de SQLite. La prueba audiovisual temporal y el almacén de 8030 se conservan en sus ubicaciones.

Para habilitar la quinta pantalla con almacenamiento permanente, inicia FastAPI desde la raíz del proyecto en una PowerShell con el puerto 8000 libre. Estas asignaciones también sustituyen la configuración temporal si reutilizas la terminal de una prueba.

```powershell
$datosFER = Join-Path $env:USERPROFILE 'Downloads\Estudio-FER-Datos'
$env:FER_DB_PATH = Join-Path $datosFER 'plataforma.sqlite3'
$env:FER_STIMULUS_CAPTURE_ROOT = Join-Path $datosFER 'imagenes'
$env:FER_STIMULUS_ROOT = Join-Path $env:USERPROFILE 'Downloads\Estudio-FER-Estimulos'
$env:FER_STIMULUS_ID = 'latemo-hmo'
$pythonFER = '.\.venv-backend\Scripts\python.exe'
& $pythonFER -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Inicia el frontend con `npm --prefix frontend run dev` en otra PowerShell. La [plataforma del participante](http://127.0.0.1:5173/) guarda las sesiones en la base seleccionada. La [consulta experimental](http://127.0.0.1:8000/resultados) lee esa base en modo de solo lectura. La [consulta del diagnóstico](http://127.0.0.1:8030/resultados) sigue disponible al ejecutar `python -m backend.app.deferred` con el Python del entorno del backend.

Para auditar sesiones experimentales guardadas, usa las rutas explícitas. En una terminal nueva, define `$datosFER` y `$pythonFER` con las asignaciones anteriores.

```powershell
$baseFER = Join-Path $datosFER 'plataforma.sqlite3'
$imagenesFER = Join-Path $datosFER 'imagenes'
& $pythonFER -m backend.app.process_deferred --database $baseFER --images $imagenesFER list
```

Con un identificador obtenido de `list`, usa `verify <id-de-sesión>` para auditar los PNG. Para una futura prueba técnica de webcam autorizada, `start <id-de-sesión> --authorize-webcam` ejecuta el procesamiento. Consulta la ejecución producida con `status <id-de-ejecución>`. Conserva `--database $baseFER --images $imagenesFER` en los tres comandos.

### Validación de la consolidación

Se identificó una única sesión audiovisual en las carpetas `fer-piloto-video*`. La consulta de solo lectura de la prueba local de *Holy Motors* confirmó 60 oportunidades, 60 PNG, cero omisiones y cero errores. Las 60 huellas SHA-256 coincidieron. Cada fotograma quedó vinculado a la presentación y tuvo un `stimulus_ms` dentro de su segundo de secuencia. La presentación terminó a los 60,994 s y la huella de SQLite coincidió antes y después de la auditoría.

En una base temporal se guardó un PNG sintético mediante la API audiovisual. El CLI verificó la entrada y ambos modelos locales devolvieron un par utilizable. La consulta experimental recuperó ese par y su tiempo relativo en la misma base. Las pruebas de integración también usaron un diagnóstico temporal con los mismos identificadores numéricos y comprobaron el aislamiento. El almacenamiento permanente se verificó vacío y disponible para futuras sesiones.

```powershell
.\.venv-backend\Scripts\python.exe -m pytest -q tests/test_experimental_storage.py tests/test_stimulus_playback.py tests/test_deferred_results.py
```

## Validación

- Cuatro pruebas de la API con SQLite temporal y datos ficticios. Verifican consentimiento, asociación con la sesión existente, integridad, reintentos, HTTP Range, acceso local y recuperación tras interrupción.
- Una prueba de Edge con MP4 y audio sintéticos y cámara simulada. Verificó cinco PNG, captura por tiempo de reproducción, pausa, bloqueo de avance y cierre después de recibir el último acuse. El CLI auditó cinco archivos válidos sin inferencia.
- Prueba breve de *Holy Motors* a través de su ruta opaca en Edge. El navegador reprodujo el video y decodificó audio. Se usaron una base temporal y un registro ficticio, sin cámara.
- Diecinueve regresiones de captura y procesamiento diferidos y compilación del frontend aprobadas.

```powershell
.\.venv-backend\Scripts\python.exe -m pytest -q tests/test_stimulus_playback.py tests/test_deferred_capture.py tests/test_deferred_processing.py
node --test tests/stimulus_playback_browser.test.mjs
npm --prefix frontend run build
```

## Archivos

- Integración del backend en `backend/app/main.py`, nueva API en `backend/app/api/stimulus_playback.py`, catálogo en `backend/app/services/stimulus_catalog.py` y vínculo en `backend/app/models/stimulus_playback.py`.
- Reutilización de la carga y persistencia de PNG en `backend/app/api/deferred.py` y `backend/app/schemas/deferred.py`. Compatibilidad del CLI en `backend/app/services/deferred_processing.py`.
- Pantalla, control de captura y conexión con Preparación en `frontend/src/StimulusScreen.tsx`, `frontend/src/stimulusPlayback.ts`, `frontend/src/ParticipantFlow.tsx` y `frontend/src/styles.css`.
- Pruebas en `tests/test_stimulus_playback.py` y `tests/stimulus_playback_browser.test.mjs`.
