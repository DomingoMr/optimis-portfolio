# Preparación de una historia limpia

Se preparó una copia de publicación independiente a partir del código disponible,
incluidos los cambios de arranque, corrección funcional y seguridad. Durante esa
preparación no se modificaron el proyecto local original ni GitHub.

Este informe describe la preparación inicial. Las mejoras posteriores continúan
sobre esa base; el [bloque 4](ENTORNO_Y_CI_BLOQUE_4.md) incorpora las fuentes PDF,
migraciones y automatización que estaban pendientes en ese momento.

## Qué se conserva en privado

El respaldo está dentro de `.local-validation/`, ignorado por Git y protegido con
permisos privados. Contiene:

- Un bundle con las ocho refs anteriores y su historia alcanzable.
- Una copia completa de `.git`, incluidos configuración, índice, reflogs y objetos
  que no necesariamente forman parte del bundle.
- Un snapshot de los archivos de trabajo en el momento del respaldo, incluidos los
  archivos nuevos y las fuentes tipográficas locales ignoradas.
- Los diffs binarios de los cambios pendientes y del índice.
- La cuarentena de datos y las evidencias locales de las validaciones anteriores.
- Manifiestos con tamaños, permisos y hashes SHA256 para verificar la recuperación.

Los entornos virtuales, cachés descargables y bytecode se conservan en su ubicación
de trabajo, pero no se incluyen en los archivos comprimidos del respaldo porque
pueden regenerarse. Los archivos del respaldo tienen permisos `600` y sus directorios
privados, `700`. El respaldo no debe subirse a un repositorio ni adjuntarse a issues.

## Cómo se prepara la copia

1. Se verifica el bundle y se prueba su restauración en un repositorio privado
   temporal, comprobando sus refs y la integridad de sus objetos.
2. Se copia únicamente el conjunto publicable de archivos actuales a un repositorio
   Git nuevo, preservando bytes y permisos ejecutables. Las fuentes tipográficas
   locales permanecen ignoradas: su empaquetado corresponde al bloque 4.
3. Se crea un único commit inicial en `main`, sin padres y sin importar objetos,
   refs, remotos o reflogs del repositorio anterior.
4. Se comprueba que el árbol del commit coincide con el snapshot publicable y que
   ambos scanners, `worktree` e `history`, devuelven cero hallazgos.
5. Se instala esa metadata Git independiente en la carpeta de trabajo, conservando
   la metadata anterior en el respaldo privado y sin sustituir el código o los
   recursos locales de la aplicación.

La copia nueva no utiliza alternates, hardlinks a objetos antiguos, grafts, replace
refs ni un historial shallow. Se comprueba con `git fsck` y con el inventario de
todos sus objetos. Las verificaciones de restauración y sus resultados quedan en
los manifiestos privados, no en la historia de publicación.

## Qué significa el resultado

Al terminar la preparación, la copia quedó en `main`, con un commit raíz y un árbol
limpio. Solo la documentación de esa preparación cambió respecto al snapshot
respaldado; el código, las pruebas y los ejemplos conservaron sus bytes. Las pruebas
funcionales y de seguridad del bloque 3 correspondían a ese código. Se comprobaron
de nuevo los tests del scanner y las propiedades de la historia nueva. Las mejoras
posteriores añaden commits sobre esa base independiente.

Los 58 hallazgos de la auditoría anterior describen el repositorio archivado,
no los ancestros de la copia nueva. No se ha aplicado una excepción al scanner para
ocultarlos: esos commits y objetos no forman parte del nuevo repositorio.

## Publicación y recuperación

Durante la preparación no se configuró un remoto ni se realizó ningún push, para
evitar importar refs con la historia anterior. La dirección del remoto previo quedó
conservada en la configuración privada respaldada.

Posteriormente se creó el repositorio independiente
[DomingoMr/optimis-portfolio](https://github.com/DomingoMr/optimis-portfolio),
inicialmente privado durante la preparación y revisión del conjunto publicable.
Se publicaron `main` desde el commit raíz limpio y `ci/optimis-reproducible` con las
mejoras de entorno, migraciones y automatización. La primera ejecución de CI puede
consultarse en [GitHub Actions](https://github.com/DomingoMr/optimis-portfolio/actions/runs/50177288603).

Para la distribución pública del portfolio se utiliza exclusivamente esta copia
con historia independiente. El repositorio original `DomingoMr/optimis` permanece
privado y sin modificaciones;
no se han borrado ni sustituido sus ramas o su historial. El respaldo ignorado y
la cuarentena no forman parte del repositorio nuevo. La publicación independiente
no sanea ni elimina objetos o copias que existan en el repositorio anterior.

Para recuperar el estado anterior, usar el respaldo en otra carpeta privada y
verificar sus hashes antes de restaurar. El bundle permite recuperar commits y refs;
el archivo completo de `.git` conserva además la metadata anterior, y el snapshot
de trabajo recupera los cambios que todavía no tenían commit. La recuperación no
requiere reemplazar esta copia limpia.
