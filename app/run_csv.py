"""
Ejecución rápida del optimizador con los CSV de app/data.

Indicar explícitamente CSV autorizados y sede de prueba; no hay datos reales por defecto.
"""

import argparse
from datetime import datetime
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Genera un PDF de planificación usando CSV locales, sin front ni base de datos."
    )
    parser.add_argument("--trabajadores", required=True, help="Ruta al CSV autorizado de trabajadores")
    parser.add_argument("--usuarios", required=True, help="Ruta al CSV autorizado de usuarios")
    parser.add_argument("--salida", default=None, help="Ruta del PDF generado")
    parser.add_argument("--sede", required=True, help="Dirección de la sede de prueba")
    parser.add_argument("--modo-ruta", choices=["walking", "driving"], default="walking")
    parser.add_argument("--modo-planificacion", choices=["coordinador", "optimizador"], default="coordinador")
    parser.add_argument("--espera-max", type=int, default=120, help="Espera máxima entre visitas, en minutos")
    parser.add_argument("--extra-max", type=int, default=30, help="Horas extra semanales máximas, en minutos")
    parser.add_argument("--continuidad", action="store_true", help="Mantiene cada usuario con el mismo trabajador")
    parser.add_argument("--sin-balanceo", action="store_true", help="Desactiva el balanceo semanal")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    t0 = datetime.now()

    from config import load_environment
    load_environment()
    from schemas.optimizacion import ParametrosOptimizacionRequest
    from services.optimizacion_service import ejecutar_optimizacion_desde_csv

    parametros = ParametrosOptimizacionRequest(
        balancear_carga_semanal=not args.sin_balanceo,
        tiempo_espera_max_minutos=args.espera_max,
        tiempo_extra_semanal_max_minutos=args.extra_max,
        continuidad_activa=args.continuidad,
        modo_ruta=args.modo_ruta,
        modo_planificacion=args.modo_planificacion,
    )
    ruta_salida = args.salida or str(APP_DIR / f"planificacion_{args.modo_planificacion}_{datetime.now().date().isoformat()}.pdf")

    print("\nOPTIMIS - ejecucion rapida desde CSV")
    print(f"  Trabajadores: {args.trabajadores}")
    print(f"  Usuarios:     {args.usuarios}")
    print(f"  Salida:       {ruta_salida}")
    print(f"  Modo ruta:    {args.modo_ruta}")
    print(f"  Planificacion:{args.modo_planificacion}")

    ruta_pdf, resumen = ejecutar_optimizacion_desde_csv(
        ruta_trabajadores=args.trabajadores,
        ruta_usuarios=args.usuarios,
        ruta_salida=ruta_salida,
        sede_central=args.sede,
        parametros=parametros,
    )

    duracion = int((datetime.now() - t0).total_seconds())
    print("\nPDF generado correctamente.")
    print(f"  Archivo: {ruta_pdf}")
    print(f"  Usuarios: {resumen['total_usuarios']}")
    print(f"  Trabajadores: {resumen['total_trabajadores']}")
    print(f"  Tiempo total: {duracion}s\n")


if __name__ == "__main__":
    main()
