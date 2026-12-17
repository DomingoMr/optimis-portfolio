# Entradas sintéticas de formato CSV

Los dos CSV de esta carpeta se han creado expresamente como ejemplos. Los nombres
y direcciones son etiquetas ficticias: no representan trabajadores, usuarios ni
domicilios reales. No proceden de una anonimización de los datos históricos.

Sirven para comprobar el formato de los cargadores CSV. Las direcciones no son
geocodificables; no lanzar estos ejemplos contra Google o Nominatim. La prueba
aislada `scripts/validate_local.py` utiliza su propio geocodificador sintético y
una matriz de rutas local, sin servicios externos.

El control de seguridad solo permite estos CSV si sus hashes coinciden con la
versión sintética revisada en `scripts/check_repository_security.py`. Cambiar una
fila exige revisar la procedencia y actualizar el hash correspondiente.
