# Estudio FER · Actividades 2.7, 2.8 y 2.9

## Referencia y alcance

Se extrajo la referencia suministrada en `prototipo-web.zip` a `design-reference/prototipo-web`. Se tomó `index.html` con `css/styles.css` y `css/propuesta.css`, en ese orden. Se revisaron `js/app.js` y los recursos originales. Se trasladaron a React la estructura de las cuatro primeras pantallas, sus reglas visuales, Inter, el logotipo y el favicon. Los estilos funcionales de la aplicación se añadieron en `frontend/src/styles.css`. El directorio local de referencia se ignora en Git. La aplicación conserva los recursos visuales que necesita dentro de `frontend/public/estudio-fer`.

| Pantalla | Funciones conectadas |
| --- | --- |
| **01 · Bienvenida** | Presentación, tarjetas, logotipo, indicador de etapa y botón **Comenzar**. |
| **02 · Información y consentimiento** | Información sobre la participación, la cámara y el almacenamiento. Aceptación explícita y provisional. **Volver** y **Aceptar y continuar**. Se puede retirar el consentimiento de una sesión activa y registrar el cierre. |
| **03 · Identificación** | Código pseudónimo asignado por el estudio, validación y creación de la sesión en SQLite. Se preserva la sesión al volver desde preparación. El formulario solicita únicamente el código. |
| **04 · Preparación** | Vista previa con permiso explícito, estado de conexión, preparación real de los dos workers, errores y cierre de la verificación. La cámara se libera al detenerla, salir de preparación, ocultar la pestaña o cerrar la sesión. |

El consentimiento actualizado se registra como `piloto-2026-11-16-r2`. Las sesiones de la versión anterior conservan su valor. Se añadió `POST /api/sessions/{id}/prepare`, que exige una sesión activa con consentimiento y carga los modelos locales. Devuelve el estado de cada worker. La solicitud no contiene una imagen ni crea fotogramas o predicciones.

## Panel técnico

El investigador abre [el panel local](http://127.0.0.1:5173/investigador) por su URL. La separación es de navegación en el prototipo local. El panel carece de autenticación propia. En las pantallas del participante, la verificación muestra la cámara en el navegador y los estados de conexión y preparación. El panel registra una sesión técnica con consentimiento antes de iniciar la captura pareada.

El panel lee de la respuesta de FastAPI el último `frame_id`, el estado por herramienta, el tiempo de inferencia, el conteo de rostros y el error del último fotograma si existe. También muestra los contadores de captura. Se mantuvo el muestreo de dos segundos, la comprobación SHA-256, el descarte pareado y el registro de predicciones y cierres en SQLite.

## Capturas comparativas

Las imágenes muestran el original a la izquierda y la aplicación React a la derecha. Se usaron las mismas dimensiones de ventana dentro de cada par. La cámara aparece apagada.

| Pantalla | Escritorio de 1366 × 900 | Móvil de 390 × 844 |
| --- | --- | --- |
| Bienvenida | [Comparativa](capturas-actividades-2.7-2.9/escritorio/01-bienvenida.png) | [Comparativa](capturas-actividades-2.7-2.9/movil/01-bienvenida.png) |
| Información y consentimiento | [Comparativa](capturas-actividades-2.7-2.9/escritorio/02-consentimiento.png) | [Comparativa](capturas-actividades-2.7-2.9/movil/02-consentimiento.png) |
| Identificación | [Comparativa](capturas-actividades-2.7-2.9/escritorio/03-identificacion.png) | [Comparativa](capturas-actividades-2.7-2.9/movil/03-identificacion.png) |
| Preparación | [Comparativa](capturas-actividades-2.7-2.9/escritorio/04-preparacion.png) | [Comparativa](capturas-actividades-2.7-2.9/movil/04-preparacion.png) |

Para regenerarlas, inicia FastAPI con una base de prueba y Vite como indica el README. Sirve la referencia activa en otra terminal y ejecuta el script desde la raíz.

```powershell
py -3.11 -m http.server 5175 --bind 127.0.0.1 --directory design-reference/prototipo-web
```

```powershell
node tests/capture_comparison.mjs
```

## Verificación y pendientes

Se verificó la navegación, la validación del código, el fallo y la recuperación de la conexión, la carga real de ambos workers, la denegación de cámara, la liberación de pistas al detener y regresar, y la ausencia de envíos de imagen desde la vista previa participante. Edge usó una cámara sintética. El panel ejecutó ambos workers sobre el PNG de prueba y mostró los mismos estados, tiempos y conteos que la API recuperó desde SQLite. También se comprobó el flujo en móvil sin desplazamiento horizontal.

Pasaron nueve pruebas de Python, cuatro pruebas de navegador y la compilación de TypeScript y Vite. Se ejecutaron los dos diagnósticos FER del README con imágenes sintéticas.

Quedan para las siguientes actividades las interfaces de estímulos, autorreporte, continuación y finalización del estudio, la revisión metodológica del consentimiento y la verificación con una webcam física autorizada. El cierre de una sesión de prueba se realiza desde preparación o desde el panel técnico.
