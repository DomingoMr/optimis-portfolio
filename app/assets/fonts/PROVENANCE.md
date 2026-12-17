# Fuentes del informe PDF

Este directorio contiene **DejaVu Sans 2.35**, estilos Book y Bold, sin
modificaciones. La versión se ha comprobado en la tabla `name` de ambos TTF.
Se incluyen en el repositorio para generar informes sin descargar recursos
durante la ejecución ni depender de las fuentes instaladas en el sistema.

## Procedencia fijada

- Repositorio oficial: <https://github.com/matplotlib/matplotlib>.
- Distribución: Matplotlib `v3.10.0`.
- Commit al que apunta la etiqueta: `8d64f03a1f501ba0019279bf2f8db3930d1fe33f`.
- Directorio de origen: `lib/matplotlib/mpl-data/fonts/ttf/`.
- Integridad: [SHA256SUMS](SHA256SUMS), calculado sobre los archivos descargados
  de ese commit. Permite detectar cambios respecto de esta copia; no sustituye
  una firma del proveedor.

| Archivo | Copia oficial fijada |
| --- | --- |
| `DejaVuSans.ttf` | [Descarga](https://raw.githubusercontent.com/matplotlib/matplotlib/8d64f03a1f501ba0019279bf2f8db3930d1fe33f/lib/matplotlib/mpl-data/fonts/ttf/DejaVuSans.ttf) |
| `DejaVuSans-Bold.ttf` | [Descarga](https://raw.githubusercontent.com/matplotlib/matplotlib/8d64f03a1f501ba0019279bf2f8db3930d1fe33f/lib/matplotlib/mpl-data/fonts/ttf/DejaVuSans-Bold.ttf) |
| `LICENSE_DEJAVU` | [Descarga](https://raw.githubusercontent.com/matplotlib/matplotlib/8d64f03a1f501ba0019279bf2f8db3930d1fe33f/lib/matplotlib/mpl-data/fonts/ttf/LICENSE_DEJAVU) |

## Licencia y distribución

[LICENSE_DEJAVU](LICENSE_DEJAVU) conserva íntegros los avisos y condiciones
distribuidos junto a estas fuentes. Cubre Bitstream Vera, los glifos procedentes
de Arev y las modificaciones DejaVu, que se declaran de dominio público.
Ambos TTF incluyen asimismo los avisos de Bitstream y Tavmjong Bah y el texto
de estas licencias en sus metadatos.

La copia y redistribución requieren conservar los avisos correspondientes.
No se han modificado los archivos ni sus nombres. Este recurso conserva su
licencia propia con independencia de la licencia del código de Optimis.

Al actualizar las fuentes, comprobar procedencia, versión y condiciones de
la nueva distribución; actualizar los tres hashes y ejecutar las pruebas PDF.
Las copias antiguas de `app/utils/` son recursos locales ignorados y no se usan.
