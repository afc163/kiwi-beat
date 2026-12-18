## KiwiBeat

Usa la IA para convertir texto, imágenes o capas en animaciones editables. Para que un botón aparezca medio segundo más tarde, mueve sus fotogramas clave sin cambiar el ritmo de las demás capas.

> **Haz que rebote un regalo**
>
> El script incluido `make_raw.py` genera la animación en tu equipo. En el bucle de cuatro segundos verás rebotar la caja, brillar las estrellas y caer el confeti.
>
> Python 3.9+ · Node.js 20.19+ · Sin clave de API
>
> [Primeros pasos](./getting-started/) [Ver todos los ejemplos](./examples/)

## Empieza con lo que tienes

- [Describe el movimiento](./generation/) Pide a tu agente que eleve el título lentamente y lo devuelva a su sitio con un rebote.
- [Separa un cartel en capas](./layers/#ming-gemini) Usa Ming o Gemini para separar el fondo, el producto y el botón.
- [Importa tus capas](./layers/) Ordena las imágenes del fondo al primer plano e indica la posición y el tamaño de cada una.
- [Edita un fotograma clave](./edit-motion/) Aumenta la compresión de la caja del 8 % al 20 % al aterrizar sin cambiar el momento del rebote.

## Elige un flujo de trabajo

| ¿Quién escribe la DSL? | Pasos |
| --- | --- |
| Tú, un agente o un script local como `make_raw.py`. La CLI no necesita una clave del modelo. | `prepare` → Crear borrador → `check` → `convert` |
| El modelo que invoca la CLI. Configura la URL de la API, la clave y el nombre del modelo. | `generate` → `convert` |

## Conserva los archivos fuente

El ejemplo guarda los resultados en `out/celebration-gift/`. Conserva el archivo editable `final.json` (DSL) y la carpeta `ctx/` junto con las imágenes originales. La carpeta contiene el contexto para validar la animación y vincular las partículas.

- [Introducción a la DSL de animación](./dsl-guide/) Cambia dos valores de `title.json` para que el título suba más.
- [Especificación de la DSL de animación](./motion-dsl/) Consulta los campos de capas y fotogramas clave o descarga el esquema JSON.
- [Guía de la CLI](./cli/) Busca comandos de validación y exportación e identifica la capa o el campo que causó un error.

## Vista previa y exportación

Abre `preview/index.html` en la carpeta de salida y compara la animación en los dos reproductores.

- **Lottie** muestra las capas normales, como la caja que rebota y el botón que aparece.
- **Galacean Effects** también reproduce partículas, como el confeti y las estrellas.

[Design Bridge](https://galacean.github.io/design-bridge/es/manual/kiwi-beat/) · [GitHub](https://github.com/galacean/kiwi-beat)
