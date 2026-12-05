# Plataforma experimental FER

Prototipo local de la tesis **Comparación de herramientas para la detección de emociones mediante el análisis de expresiones faciales**. La investigación comparará Py-Feat y EmotiEffLib frente al autoinforme emocional posterior a cada estímulo. Las primeras cuatro pantallas aplican la identidad visual de Estudio FER. El panel técnico incorpora la captura con inferencia pareada.

## Ejecutar en Windows 11

Usa Python 3.11 de 64 bits, Node.js 22.12 o posterior de la rama 22 y npm. Abre dos terminales PowerShell en la raíz del proyecto.

**Terminal 1 · Backend**

```powershell
py -3.11 -m venv .venv-backend
.\.venv-backend\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv-backend\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 · Frontend**

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Abre [Estudio FER](http://127.0.0.1:5173/), pulsa **Comenzar** y lee el consentimiento. En **Información del participante**, escribe la edad en años cumplidos y elige una opción de género si deseas responder. Al continuar, el sistema asigna el código pseudónimo y confirma el registro. En **Preparación** puedes comprobar la conexión, cargar ambos modelos con **Preparar herramientas** y solicitar acceso local a la cámara con **Verificar cámara**. La vista previa permanece en el navegador. **Terminar preparación** cierra la sesión de prueba.

En consentimiento puedes elegir **No participar** o, si ya registraste tu código, **Retirar consentimiento y salir**. Una recarga de la misma pestaña permite recuperar un registro confirmado. Consulta las pruebas, las capturas y el recorrido manual en el [informe de TS-2.7](docs/modulo-encuesta-identificacion.md).

El [panel técnico](http://127.0.0.1:5173/investigador) se abre por su URL en el equipo local. Registra una sesión técnica con consentimiento y un código como `TEST-001`. Pulsa **Iniciar captura** para enviar un fotograma cada dos segundos al coordinador. Para probar la inferencia, primero instala los entornos y pesos descritos más abajo. Vite redirige `/api` al puerto `8000`. También están disponibles la [API de salud](http://127.0.0.1:8000/api/health) y [Swagger local](http://127.0.0.1:8000/docs).

Antes de iniciar la captura técnica, pulsa **Preparar herramientas** y espera **Disponible** en ambas. El sistema carga y calienta los modelos con píxeles generados y registra por separado esos tiempos. El panel permite variar el intervalo y la resolución máxima dentro de esta prueba; la configuración inicial sigue en 2 s y 640 × 480. Las cajas se dibujan sobre una copia visual en memoria del último PNG procesado.

En Windows, la plataforma principal crea `Downloads\Estudio-FER-Datos\plataforma.sqlite3` en el perfil del usuario, junto con `imagenes/` y `resultados/`. `FER_DB_PATH` permite elegir otra base. Para el piloto audiovisual se requieren un catálogo y un candidato autorizados. La captura persistente se habilita con `FER_STIMULUS_ID` y la autorización de almacenamiento en la quinta pantalla. [Configuración y prueba audiovisual](docs/integracion-estimulos-audiovisuales.md#almacenamiento-experimental).

El diagnóstico de captura diferida se inicia por separado con `.\.venv-backend\Scripts\python.exe -m backend.app.deferred`. Guarda en la carpeta hermana `Estudio-FER-Diferido`, fuera del repositorio, un PNG por segundo, desde video sintético o desde una cámara autorizada para la prueba técnica personal. Los fotogramas quedan pendientes de procesamiento; este módulo no invoca Py-Feat ni EmotiEffLib. La prueba personal corresponde a la sesión 2: 59 PNG de 60 oportunidades, con omisión de la secuencia 56. Su ejecución 1 contiene 118 resultados vigentes verificados, 59 por herramienta. El tesista confirmó el procesamiento y la interfaz de consulta; la presentación definitiva, la homologación y la conservación de imágenes siguen pendientes de revisión con el director. [Instrucciones y resultados del diagnóstico](docs/captura-almacenamiento-diferido.md).

El procesamiento posterior se ejecuta desde PowerShell. Usa un worker CPU a la vez y comprueba el SHA-256 de cada PNG antes de enviarlo.

```powershell
$pythonFER = '.\.venv-backend\Scripts\python.exe'
& $pythonFER -m backend.app.process_deferred list
& $pythonFER -m backend.app.process_deferred frames 1
& $pythonFER -m backend.app.process_deferred verify 1
& $pythonFER -m backend.app.process_deferred start 1
& $pythonFER -m backend.app.process_deferred status 1
```

Sustituye los números por los identificadores de la sesión sintética y de la ejecución. `resume` retoma una ejecución interrumpida y `retry-errors` registra nuevos intentos para los errores terminales. Una prueba técnica personal de webcam requiere `--authorize-webcam` en cada orden que ejecute los modelos. [Informe y comandos del procesamiento diferido](docs/procesamiento-diferido-fer.md).

La [consulta de la plataforma](http://127.0.0.1:8000/resultados) lee la base experimental y la [consulta del diagnóstico](http://127.0.0.1:8030/resultados) lee la base del puerto 8030. La misma interfaz permite seleccionar una sesión y una ejecución, comparar etiquetas, consultar detalles y revisar tiempos. Para dirigir el CLI al almacenamiento experimental, usa `--database` y `--images` con las rutas correspondientes. [Comandos para la base experimental](docs/integracion-estimulos-audiovisuales.md#almacenamiento-experimental).

## Pruebas

Desde la raíz del proyecto instala las dependencias de prueba y ejecuta la suite de Python.

```powershell
.\.venv-backend\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv-backend\Scripts\python.exe -m pytest -q
```

Para las pruebas de navegador inicia el backend con una base de prueba independiente y deja Vite en ejecución. Las pruebas usan la cámara sintética de Edge y los dos workers reales. Requieren los pesos locales descritos abajo.

```powershell
$env:FER_DB_PATH = Join-Path $env:TEMP ('fer-prueba-' + [guid]::NewGuid() + '.sqlite3')
.\.venv-backend\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

En otra terminal, desde la raíz, ejecuta las pruebas y compila.

```powershell
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
```

El diagnóstico diferido tiene además la suite `node --test tests/deferred_browser.test.mjs` y el ensayo `node tests/deferred_benchmark.mjs --minutes 1`. Requieren su propio servidor, SQLite y directorio de imágenes temporales; sigue la [configuración de pruebas aisladas](docs/captura-almacenamiento-diferido.md#pruebas-con-sqlite-temporal) para dirigirlos al puerto de prueba y conservar intacto el almacén personal. Las pruebas usan vídeo sintético o pistas simuladas, sin activar la cámara física.

## Reproducir el diagnóstico FER

Los entornos de los workers son independientes del backend. Desde la raíz, instala las bibliotecas sin cargar pesos.

```powershell
py -3.11 -m venv .venv-pyfeat
.\.venv-pyfeat\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.11.0+cpu torchvision==0.26.0+cpu
.\.venv-pyfeat\Scripts\python.exe -m pip install -r backend\workers\pyfeat\requirements.txt

py -3.11 -m venv .venv-emotiefflib
.\.venv-emotiefflib\Scripts\python.exe -m pip install -r backend\workers\emotiefflib\requirements.txt
```

Para ejecutar EmotiEffLib, usa el modelo ONNX de 8,25 MB de la revisión de diagnóstico y el detector provisional YuNet de 232 589 bytes.

```powershell
New-Item -ItemType Directory -Force data\models
Invoke-WebRequest -Uri 'https://raw.githubusercontent.com/sb-ai-lab/EmotiEffLib/af25e14bafb151bcc285f8c55dd32ee44498dba0/models/affectnet_emotions/onnx/mbf_va_mtl.onnx' -OutFile data\models\mbf_va_mtl.onnx
Get-FileHash data\models\mbf_va_mtl.onnx
curl.exe --fail --location 'https://media.githubusercontent.com/media/opencv/opencv_zoo/f12e12798e8314f7c074a6656816c048dcc95b7a/models/face_detection_yunet/face_detection_yunet_2023mar.onnx' --output data\models\face_detection_yunet_2023mar.onnx
Get-FileHash data\models\face_detection_yunet_2023mar.onnx
```

Para reproducir la prueba completa en otro equipo, descarga los dos pesos de Py-Feat de las revisiones indicadas si cuentas con autorización. Suman 255,42 MB. Cada adaptador comprueba los SHA-256 de sus pesos antes de cargar el modelo.

```powershell
curl.exe --fail --location 'https://huggingface.co/py-feat/face_multitask_v2/resolve/d710b6f48edfed379ba422953ee2f123e250e698/face_multitask_v28.safetensors?download=true' --output data\models\face_multitask_v28.safetensors
curl.exe --fail --location 'https://huggingface.co/py-feat/retinaface_r34/resolve/15191e03665fbf49e7610a1aee8d643f8a9119ca/model.safetensors?download=true' --output data\models\retinaface_r34.safetensors
```

Ejecuta la prueba histórica del clasificador sobre la ilustración y la prueba de la segunda etapa con los dos detectores y SQLite temporal.

```powershell
.\.venv-backend\Scripts\python.exe -m tests.fer_probe
.\.venv-backend\Scripts\python.exe -m tests.stage2_probe
```

Para medir las cinco frecuencias de 0,5 a 3 segundos, con ensayos breves y sostenidos y monitor de CPU/RAM, usa el siguiente comando. Este recorrido completo requiere aproximadamente seis minutos más la inicialización.

```powershell
.\.venv-backend\Scripts\python.exe -m tests.capture_benchmark --output data\captura-benchmark.json
```

El [informe TS-2.8 y TS-2.9](docs/captura-deteccion-facial.md) contiene las mediciones del 21 de noviembre, las capturas de interfaz y el procedimiento manual con pruebas de 30 segundos y diez minutos. Esa guía utiliza la webcam física exclusivamente cuando el usuario solicita su activación.

Ambos comandos imprimen JSON. La segunda prueba genera composiciones de 640 × 480 con cero, uno y dos rostros sintéticos, mide el procesamiento pareado y comprueba la admisión bajo carga. Si falta algún peso durante una sesión, la API registra un error para su herramienta. La pantalla de bienvenida y el registro de sesiones funcionan sin cargar modelos.

## Control de versiones y archivos locales

El código de `backend/`, `frontend/` y `tests/`, los manifiestos de dependencias y sus versiones, las instrucciones y la documentación técnica se versionan con Git. `data/.gitkeep` conserva la carpeta de datos vacía al clonar. Los entornos virtuales, dependencias instaladas, compilaciones, bases de datos, registros, temporales, credenciales, respaldos y pesos descargados quedan excluidos mediante `.gitignore`.

Los medios se ignoran por defecto. Las excepciones revisadas son `tests/fixtures/synthetic-face.png` (ilustración sintética), las ocho comparativas de `docs/capturas-actividades-2.7-2.9/`, las dos capturas de `docs/captura-deteccion-facial/` con una fuente de vídeo sintética y las diez capturas de `docs/capturas-modulo-encuesta-identificacion/` con respuestas ficticias y cámara apagada. Los JSON de diagnóstico conservados en `docs/` corresponden a pruebas sintéticas; no deben sustituirse por resultados de participantes reales.

La referencia original en `design-reference/` permanece local. Los recursos activos de `frontend/public/estudio-fer/` incluyen el logotipo y favicon SVG de Estudio FER y las fuentes Inter con su licencia SIL Open Font License. Antes de incorporar otro recurso visual, revisa su procedencia, licencia, contenido y metadatos.

Guarda los datos reales y las imágenes de participantes fuera del árbol del proyecto, incluso con un repositorio privado. `.gitignore` no inspecciona el contenido ni protege archivos ya versionados; evita forzar su inclusión con `git add -f`. Antes de cada commit, revisa `git status --short`, `git diff --cached --stat` y `git diff --cached`. Para comprobar la regla que excluye un archivo, usa `git check-ignore -v -- ruta/al/archivo`.

Un commit registra una versión local. El envío a GitHub requiere una acción posterior y autorización explícita. Puedes consultar el historial con `git log --oneline --decorate` y los archivos del último commit con `git show --stat HEAD`.

## Estructura y alcance

- `frontend/` contiene las cuatro pantallas, los estilos activos de Estudio FER y el panel técnico de captura.
- `backend/app/` contiene la API REST, SQLite, la validación de la entrada y el coordinador de inferencia.
- `backend/workers/` contiene los adaptadores FER locales. Cada uno corre con su propio Python y mantiene el modelo cargado para las siguientes solicitudes.
- `data/` contiene archivos locales ignorados por Git. `tests/` contiene las pruebas y la imagen sintética.
- [AGENTS.md](AGENTS.md) define las reglas de trabajo. El [diagnóstico inicial](docs/diagnostico.md) y el [diagnóstico de captura](docs/captura-etapa-2.md) conservan las mediciones anteriores. La [adaptación visual histórica](https://github.com/AlfredoAta21/fer-plataforma/blob/b8d8b39e8056cd07be4584c50603c2e641863463/docs/adaptacion-actividades-2.7-2.9.md) reúne las comparativas del prototipo. El [incremento de captura y detección](docs/captura-deteccion-facial.md) documenta el estado actual.

La captura del panel técnico selecciona como máximo un fotograma cada 2 segundos y usa una sola solicitud en curso por pestaña. El coordinador admite un fotograma por vez y ejecuta las dos inferencias en paralelo. SQLite conserva consentimiento, metadatos, estados y puntuaciones. Los PNG y los recortes permanecen en memoria durante el procesamiento. Si una presentación ya existe, la API permite asociarla al fotograma solo cuando pertenece a su sesión.
