# Avisos de terceros y alcance de las licencias

El código propio de Optimis se ofrece para evaluación técnica con los permisos
limitados de [LICENSE](LICENSE). Esa política no sustituye las condiciones de
las dependencias, tipografías u otros componentes de terceros.

## Tipografías incluidas

Los archivos `DejaVuSans.ttf` y `DejaVuSans-Bold.ttf` de
[app/assets/fonts](app/assets/fonts) son DejaVu Sans 2.35, estilos Book y Bold,
sin modificar. Su [procedencia fijada](app/assets/fonts/PROVENANCE.md) identifica
la distribución Matplotlib v3.10.0 y el commit de origen. El
[manifiesto de integridad](app/assets/fonts/SHA256SUMS) registra los dos TTF y su
archivo de licencia.

[LICENSE_DEJAVU](app/assets/fonts/LICENSE_DEJAVU) conserva los avisos y condiciones
Bitstream Vera y Arev; las modificaciones DejaVu se declaran de dominio público.
Las fuentes mantienen esas condiciones propias. Al redistribuirlas, conservar
los avisos y respetar las condiciones relativas a cambios y nombres. El permiso
de evaluación del código de Optimis no convierte las fuentes en código propio
ni sustituye su licencia.

## Dependencias Python

[requirements.txt](requirements.txt) identifica las dependencias de ejecución;
[constraints-validated.txt](constraints-validated.txt) fija las versiones del
entorno revisado. La tabla distingue sus licencias declaradas y no extiende
ninguna de ellas al código propio de Optimis.

| Dependencia directa | Versión del snapshot | Licencia declarada |
| --- | --- | --- |
| FastAPI | 0.168.2 | MIT |
| Uvicorn | 0.58.0 | BSD-3-Clause |
| SQLAlchemy | 2.1.10 | MIT |
| Alembic | 1.20.1 | MIT |
| Pydantic | 2.14.4 | MIT |
| psycopg2-binary | 2.9.13 | LGPL con excepciones; conservar el texto concreto del paquete |
| python-dotenv | 1.2.4 | BSD-3-Clause |
| python-multipart | 0.0.36 | Apache-2.0 |
| OR-Tools | 9.15.6755 | Apache-2.0 |
| fpdf2 | 2.9.0 | LGPL-3.0-only |
| geopy | 2.5.0 | MIT |
| Requests | 2.34.2 | Apache-2.0 |
| pypdf, validación | 7.4.1 | BSD-3-Clause |

El cierre transitivo también contiene otros ámbitos: por ejemplo, `certifi`
declara MPL-2.0 y NumPy incluye una expresión compuesta con varias licencias.
Las herramientas de [validación](requirements-validation.txt) y
[revisión de dependencias](requirements-security.txt) mantienen sus propios
textos y avisos. El conjunto no se describe como una distribución íntegramente
MIT o Apache.

La evidencia de cada distribución está en su metadata `License-Expression`,
`License`, clasificadores y archivos de licencia/avisos correspondientes. Esta
tabla es un índice de las dependencias directas, no un sustituto de todos los
textos incluidos en sus paquetes.

## Datos de ejemplo

Los CSV de [examples](examples/README.md) son ejemplos ficticios fabricados para
el proyecto, según la declaración de procedencia que los acompaña. No son datos
de un cliente ni una anonimización de los datos históricos. Mantener esa
separación al preparar material que se vaya a compartir.

## Distribución y mantenimiento

El repositorio de fuentes no vendoriza las dependencias instaladas ni sus
paquetes binarios. Si se distribuyen por separado una imagen, aplicación
compilada, dependencias o fuentes modificadas, conservar los textos de licencia,
atribuciones y avisos exigidos por los componentes incluidos. El permiso de
evaluación de Optimis no los relicencia.

Al actualizar las dependencias o las fuentes tipográficas, revisar su nueva
procedencia, versiones y condiciones y mantener este índice coherente con los
manifiestos y avisos correspondientes.
