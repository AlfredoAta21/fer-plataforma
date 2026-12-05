# Consulta preliminar de resultados de Estudio FER

## Diagnóstico y alcance

El incremento se realizó en `feature/procesamiento-diferido-fer`, sobre el trabajo local de procesamiento diferido. La rama parte del commit `22c577d`. Los archivos locales de procesamiento y el informe de cierre previo se conservaron. La aplicación independiente ya sirve el diagnóstico de captura en el puerto 8030. La consulta incorpora una ruta separada con el mismo logotipo, Inter y los colores azul grisáceo de las pantallas de Estudio FER. Usa HTML, CSS y JavaScript locales, como el diagnóstico independiente. El frontend React, el panel técnico original, las pantallas del participante y la captura diferida conservan sus archivos y rutas existentes.

La consulta reutiliza `deferred_capture`, `deferred_frame`, `processing_run`, `processing_input`, `processing_result` y `processing_attempt`. Cada combinación de ejecución, UUID y herramienta se enlaza con el intento vigente mediante `latest_attempt`. La tabla compara por UUID del manifiesto y pagina en SQLite antes de devolver los resultados. La ampliación no requiere una migración. Una sesión sin ejecuciones se muestra con un aviso y el selector deshabilitado.

## Uso

Desde la raíz del proyecto, inicia el diagnóstico local. Si ya tienes la versión anterior abierta en el puerto 8030, detenla con **Ctrl+C** antes de ejecutar el comando.

```powershell
.\.venv-backend\Scripts\python.exe -m backend.app.deferred
```

1. Abre la página de resultados y elige una sesión y su ejecución. Verás la fuente, la fecha, el número almacenado y los estados del registro. [Consulta local](http://127.0.0.1:8030/resultados)
2. Revisa los indicadores. **Procesados por ambas** cuenta los pares con `ok`, `no_face` o `multiple_faces` en ambos lados. Los **pares terminales** también pueden incluir errores. Las predicciones utilizables requieren `ok`, un rostro, una etiqueta y una puntuación registrada para esa clase. Un par utilizable requiere dos predicciones de este tipo.
3. Selecciona **Coincidencia literal** u **Homologación provisional**. La homologación equipara `Happy` con `Happiness` y `Sad` con `Sadness` y conserva las demás etiquetas. `Contempt` permanece como categoría independiente. Si falta una salida utilizable, el resultado es **No comparable**. La coincidencia solo expresa igualdad de etiquetas bajo la modalidad escogida.
4. Filtra por coincidencia, etiqueta de cada herramienta, estado de alguna herramienta o número de secuencia. La búsqueda se aplica con **Buscar**. Puedes elegir 10, 25 o 50 filas por página. El orden es por secuencia original. El tiempo relativo usa el comienzo de la presentación si está registrado. En otro caso se cuenta desde el primer PNG guardado en la sesión.
5. Pulsa **Ver detalle** para consultar las puntuaciones y coordenadas registradas. Py-Feat se identifica como softmax. EmotiEffLib se identifica como logits y conserva sus valores numéricos originales. La integridad indica qué worker confirmó el UUID, la fecha y el SHA-256 durante el procesamiento previo. Los campos ausentes se muestran con un guion. Los PNG y los recortes quedan fuera de la consulta.
6. La tabla de rendimiento muestra los recuentos, la distribución de los tiempos de inferencia y el tiempo total de etapa. La gráfica usa la media de inferencia por fotograma. Los FPS se calculan con los resultados procesados y el tiempo de etapa registrado.

## Endpoints locales

Los endpoints de datos comienzan con `/api/deferred/results` y son `GET`.

| Ruta | Devuelve |
| --- | --- |
| `/sessions` | Fuente, fecha, estado de captura, fotogramas y estado de la ejecución más reciente. |
| `/sessions/{session_id}/runs` | Ejecuciones de la sesión, con identificador, fecha y estado. |
| `/runs/{run_id}/summary` | Contadores, huecos, omisiones registradas y etiquetas disponibles. |
| `/runs/{run_id}/frames` | Filas paginadas. Acepta `mode`, `agreement`, `pyfeat`, `emotiefflib`, `status`, `sequence`, `page` y `page_size`. |
| `/runs/{run_id}/frames/{frame_id}` | Detalle dentro de la ejecución indicada. Acepta `mode`. |
| `/runs/{run_id}/performance` | Métricas agregadas de cada herramienta a partir del intento vigente. |

Cada petición abre SQLite en `mode=ro`, aplica `PRAGMA query_only=ON` y usa una transacción de lectura. La UI carga los recursos desde el propio servidor. La API valida cliente y cabecera `Host` de loopback, responde con `Cache-Control: no-store` y restringe cámara y micrófono en la vista. Ninguna ruta de consulta abre el directorio de imágenes, prepara workers o dispara inferencias.

## Reproducir pruebas con datos ficticios

En la raíz del proyecto, crea la base temporal e inicia la aplicación. Los resultados del siguiente ejemplo son inventados y el directorio de imágenes queda vacío.

```powershell
$pruebaResultados = Join-Path $env:TEMP ('fer-consulta-' + [guid]::NewGuid())
.\.venv-backend\Scripts\python.exe -m tests.deferred_results_fixture $pruebaResultados
$env:FER_DEFERRED_DB_PATH = Join-Path $pruebaResultados 'fixtures.sqlite3'
$env:FER_DEFERRED_ROOT = Join-Path $pruebaResultados 'images'
.\.venv-backend\Scripts\python.exe -m uvicorn backend.app.deferred:app --host 127.0.0.1 --port 8031
```

En otra terminal de la raíz, ejecuta las pruebas de consulta.

```powershell
.\.venv-backend\Scripts\python.exe -m pytest -q tests/test_deferred_results.py
$env:FER_RESULTS_TEST_URL = 'http://127.0.0.1:8031'
node --test tests/deferred_results_browser.test.mjs
```

## Validación con datos ficticios

| Prueba | Resultado |
| --- | --- |
| Backend con `python -m pytest -q` | 43 aprobadas. Seis corresponden a la API nueva. |
| Consulta de resultados en Edge con `node --test tests/deferred_results_browser.test.mjs` | 3 aprobadas. Incluyen filtros, detalle con puntuaciones originales y diseño móvil. |
| Diagnóstico de captura diferida con `node --test tests/deferred_browser.test.mjs` | 7 aprobadas con fuentes simuladas. |
| Panel del investigador y flujo del participante con `npm --prefix frontend test` | 10 aprobadas con datos de prueba y fuente simulada. |
| Captura sintética de un minuto | 60 oportunidades y 60 PNG almacenados, con un intervalo medio de 1000,04 ms. Cero omisiones y errores. |
| Compilación con `npm --prefix frontend run build` y dependencias con `python -m pip check` | Ambas verificaciones completadas sin errores. |

## Comprobación local autorizada

Se consultaron en el navegador los 59 fotogramas de la sesión 2 y la ejecución 1, que figura como completada. La captura tuvo 60 oportunidades y omitió la secuencia 56. La tabla conservó el salto de 55 a 57. Los registros vigentes contienen 118 predicciones utilizables, 59 pares utilizables y cero errores. En el historial, ambas herramientas confirmaron la identidad de los 59 fotogramas.

| Herramienta | Fotogramas procesados | Predicciones utilizables | Media de inferencia |
| --- | ---: | ---: | ---: |
| Py-Feat | 59 | 59 | 823,26 ms |
| EmotiEffLib | 59 | 59 | 20,03 ms |

La comprobación anterior consultó los resultados sin abrir PNG. En el cierre final se leyeron los bytes de los 59 PNG exclusivamente para verificar SHA-256 y tamaño, sin visualizarlos ni ejecutar inferencias. La revisión final de solo lectura de la sesión 2 y la ejecución 1 confirmó 59 PNG almacenados de 60 oportunidades, con omisión de la secuencia 56. Los SHA-256 de los 59 archivos coinciden con SQLite y el manifiesto. Hay 118 resultados vigentes, 59 por herramienta, con UUID, timestamp UTC y SHA-256 confirmados; no hay duplicados, errores ni resultados pendientes. SQLite devolvió integridad correcta y cero infracciones de claves foráneas. Los bytes de la base permanecieron iguales antes y después de la revisión. No se ejecutaron modelos ni se modificaron imágenes o registros. La evidencia publicada se limita a cifras agregadas.

El tesista confirmó personalmente el funcionamiento del procesamiento diferido mediante Py-Feat y EmotiEffLib y el funcionamiento y la presentación de la nueva interfaz de consulta. Esta confirmación personal se distingue de las pruebas automatizadas previas. La presentación definitiva de resultados, la homologación de etiquetas y la política de conservación de imágenes quedan pendientes de revisión con el director.

## Archivos de este ajuste

- Integración en la aplicación existente en `backend/app/deferred.py`.
- Contrato y consultas en `backend/app/schemas/deferred_results.py`, `backend/app/services/deferred_results.py` y `backend/app/api/deferred_results.py`.
- Interfaz en `backend/app/diagnostics/resultados.html`, `backend/app/diagnostics/resultados.css` y `backend/app/diagnostics/resultados.js`.
- Pruebas y preparación de resultados ficticios en `tests/test_deferred_results.py`, `tests/deferred_results_fixture.py` y `tests/deferred_results_browser.test.mjs`.
- Documentación en `README.md` y `docs/interfaz-consulta-resultados.md`.

La rama sigue en `feature/procesamiento-diferido-fer` sobre `22c577d`. El incremento se prepara para commit y push en esta rama, sin merge con main. El informe previo de cierre permanece local y fuera de este incremento.

## Límites

La homologación y la presentación de resultados son provisionales. Quedan para revisión con el director la interpretación de las etiquetas, la visualización de imágenes reales, las condiciones de retención y la futura exportación. La comparación se limita a etiquetas guardadas y no mide exactitud emocional. La interfaz muestra el estado persistido de la ejecución. El CLI mantiene la detección de procesos interrumpidos y su recuperación.

## Evidencia reutilizada en el cierre

Se conservan los resultados previos de 63 pruebas automatizadas aprobadas (43 backend, 10 frontend original, 7 captura diferida y 3 consulta). No se ejecutaron de nuevo las suites ni los benchmarks; el cierre añade la revisión específica de integridad de solo lectura y la confirmación del tesista.
