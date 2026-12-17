# Five-Minute Curiosity

Cinco minutos al día para aprender algo nuevo: un reto diario de 8 preguntas, la explicación de cada respuesta, una racha
que crece contigo y repaso de lo que fallas. Gratis, sin cuenta, sin anuncios y sin rastreo.

## Descargar

[**Descargar la última versión (APK)**](https://github.com/myfriend2525/FiveMinuteCuriosity-releases/releases/latest/download/FiveMinuteCuriosity.apk)

Requiere Android 7.0 o superior. La primera vez, Android te pedirá permitir instalar apps desde tu navegador o tu
gestor de archivos. Después, la app se actualiza sola: te avisa cuando hay una versión nueva.

## ¿Ves un error en una pregunta?

Toca **«¿Ves un error? Repórtalo»** debajo de la explicación, o [abre un reporte aquí](https://github.com/myfriend2525/FiveMinuteCuriosity-releases/issues/new).

## Cómo funciona este repositorio

- `contenido/banco.json`: el banco de preguntas que la app descarga cada día, con el reto del día.
- `herramientas/generar.py`: el programa que escribe las preguntas nuevas con Gemini. Otra pasada las revisa
  respondiéndolas sin ver la respuesta, y se descartan las dudosas o no aptas para todas las edades.
- `.github/workflows/contenido-diario.yml`: lo corre todos los días a las 4:15 a. m. (hora de Colombia).
- Las versiones de la app se publican en [Releases](https://github.com/myfriend2525/FiveMinuteCuriosity-releases/releases).

Ilustraciones: [Fluent Emoji](https://github.com/microsoft/fluentui-emoji) de Microsoft (licencia MIT).
Tipografía: Plus Jakarta Sans (SIL Open Font License).
