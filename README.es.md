# Indexador de preventas de figuras

[![Apóyame en Ko-fi](https://img.shields.io/badge/Ko--fi-Ap%C3%B3yame-FF5E5B?logo=ko-fi&logoColor=white)](https://ko-fi.com/valerianai)
[![CI](https://github.com/Valerian-AI/amiami-preorder-index/actions/workflows/ci.yml/badge.svg)](https://github.com/Valerian-AI/amiami-preorder-index/actions/workflows/ci.yml)

Lleva el control de tus preventas de figuras de **AmiAmi** y **Good Smile Company** en un solo
lugar: precios, meses de lanzamiento, fechas de pago, estado de cada pedido y lo que gastas en
las divisas que te interesan. Todo funciona en tu propia computadora.

**Gratis y sin anuncios.** Si te sirve, puedes [dejar una propina en Ko-fi](https://ko-fi.com/valerianai).
*English: [README.md](README.md)*

![Panel principal](docs/screenshots/dashboard-es.png)

## Qué hace

- **Dos tiendas:** pega un enlace de producto de AmiAmi o de Good Smile Company y la app lee el
  nombre, el precio, el mes de lanzamiento y la imagen.
- **Tus propias divisas:** los precios se guardan en yenes y se convierten hasta en tres divisas
  que tú elijas (USD, EUR, GBP, MXN, CAD y unas 25 más). Los tipos de cambio vienen del servicio
  gratuito [Frankfurter](https://frankfurter.dev); sin conexión se usan los últimos conocidos y la
  app lo avisa.
- **Historial de precios:** se registra cada cambio de precio. Abre la gráfica en cualquier tarjeta
  para ver cómo se movió el precio y detectar bajadas de un vistazo.
- **Recordatorios de pago:** un aviso muestra los pagos que vencen pronto o ya vencieron. También
  puedes activar notificaciones de escritorio, o descargar un archivo de calendario (.ics) con
  todas las fechas límite para que tu app de calendario te avise, incluso con esta app cerrada.
- **Registro y totales:** estado, número de pedido, mes del pedido, fechas límite, notas, totales
  por mes y un total general o por año, con un filtro de «solo no pagados».
- **Inglés y español**, con cambio en cualquier momento.
- **Privada:** sin cuentas, sin anuncios, sin rastreo. Tus pedidos se quedan en un archivo de tu
  computadora.
- Botón de **respaldo** de tu base de datos.

## Descarga (Windows)

1. Entra a la [última versión](https://github.com/Valerian-AI/amiami-preorder-index/releases/latest)
   y descarga **FigurePreOrderIndexer.exe**.
2. Haz doble clic. Se abre una ventana y tu navegador muestra la app. Deja la ventana abierta
   mientras usas la app; ciérrala para salir.

Necesitas Windows 10 u 11 con **Microsoft Edge** (ya viene instalado) o Google Chrome.

> **Windows puede mostrar una advertencia la primera vez.** El programa no está firmado
> digitalmente (los certificados cuestan dinero), así que SmartScreen puede mostrar «Windows
> protegió tu PC». Haz clic en **Más información** y luego en **Ejecutar de todas formas**.
> Algunos antivirus también desconfían de programas nuevos sin firma; es una falsa alarma común.
> Para comprobar la descarga, compara su SHA-256 con `SHA256SUMS.txt` de la misma versión
> (`Get-FileHash FigurePreOrderIndexer.exe` en PowerShell).

Tus datos se guardan en `%LOCALAPPDATA%\FigurePreOrderIndexer`. Usa el botón **Respaldo** antes de
actualizar y reemplaza el `.exe` por el más reciente para actualizar.

## Cómo se usa

1. Pega un enlace de producto y haz clic en **Indexar artículo**.
   - **AmiAmi:** se abre una ventana del navegador para cargar la página. Déjala hasta que se
     cierre sola. Si AmiAmi muestra una verificación de seguridad, complétala en esa ventana e
     inténtalo de nuevo. El navegador lo recordará la próxima vez.
   - **Good Smile Company:** se lee en segundo plano; solo se abre una ventana del navegador si
     no se puede leer de otra forma.
2. Anota envío, fecha del pedido y fecha límite de pago si las conoces. En Good Smile Company la
   fecha límite se rellena con una *estimación* (las tarjetas se cobran unas 2 a 3 semanas antes
   del envío); edítala cuando sepas la fecha real.
3. Haz clic en **Sincronizar** en una tarjeta de vez en cuando para actualizar el precio y el mes
   de lanzamiento. Si una página no se puede leer, se conservan tus valores guardados y se te
   avisa qué faltó.
4. Abre **Ajustes** para elegir idioma, divisas y recordatorios.

## Solución de problemas

- **«No se encontró un navegador compatible»:** instala Microsoft Edge o Google Chrome. Para
  probarlo, abre el Símbolo del sistema en la carpeta del programa y ejecuta
  `FigurePreOrderIndexer.exe --check-browser`.
- **La tienda muestra una verificación de seguridad:** complétala en la ventana del navegador que
  se abrió y vuelve a intentarlo.
- **No se puede abrir desde otro dispositivo:** es a propósito; la app solo responde en la
  computadora donde se ejecuta.
- **Otro problema:** ejecuta `FigurePreOrderIndexer.exe --self-test` e incluye lo que muestre al
  reportarlo.

## Límites conocidos

- Los precios y fechas salen de las páginas web de las tiendas, así que un rediseño puede impedir
  leerlas. La app te avisa en lugar de adivinar. Reporta los problemas en los
  [issues](https://github.com/Valerian-AI/amiami-preorder-index/issues).
- Las páginas de Good Smile Company se leen como las muestra la tienda japonesa (precios en yenes,
  mes de envío en lugar de un día exacto).
- Los recordatorios solo aparecen mientras la app está abierta. El archivo de calendario funciona
  siempre.
- Por ahora solo Windows; en macOS y Linux se puede ejecutar desde el código fuente (ver README
  en inglés).

## Privacidad

Sin cuentas, sin analíticas, sin anuncios. El único tráfico de internet son las páginas de las
tiendas que le pides cargar y la consulta de tipos de cambio. Tus pedidos nunca salen de tu
computadora. La app solo acepta solicitudes de la computadora donde se ejecuta.

## Licencia

Gratis para usar, **no es código abierto**. Consulta [LICENSE](LICENSE) (en inglés): puedes usar el
programa libremente, pero no copiarlo, redistribuirlo ni modificarlo. Los componentes de terceros
están en [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt). Es una herramienta no oficial, sin
relación con AmiAmi ni con Good Smile Company.
