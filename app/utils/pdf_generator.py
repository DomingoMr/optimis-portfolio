from pathlib import Path
from fpdf import FPDF
from fpdf.enums import MethodReturnValue

_DIR_FUENTES = Path(__file__).resolve().parents[1] / "assets" / "fonts"
FUENTE_NORMAL = str(_DIR_FUENTES / "DejaVuSans.ttf")
FUENTE_NEGRITA = str(_DIR_FUENTES / "DejaVuSans-Bold.ttf")

DIAS_LABEL = {
    "lunes": "Lun", "martes": "Mar", "miercoles": "Mie",
    "jueves": "Jue", "viernes": "Vie",
}


class GeneradorPDF(FPDF):
    pass


def _seccion(pdf, titulo, margen=12):
    pdf.set_fill_color(40, 60, 100)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("DejaVu", "B", 9)
    pdf.set_x(margen)
    pdf.cell(0, 6, f"  {titulo}", border=0, fill=True,
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(1)


def _check_salto(pdf, espacio_necesario, margen):
    if pdf.get_y() + espacio_necesario > pdf.h - margen:
        pdf.add_page()
        pdf.set_y(12)


def _fmt_minutos(minutos):
    minutos = int(round(minutos or 0))
    signo = "-" if minutos < 0 else ""
    minutos = abs(minutos)
    return f"{signo}{minutos // 60}h {minutos % 60}m"


def _fmt_pct(valor):
    return f"{float(valor or 0):.1f}%"


def _kpi_card(pdf, x, y, w, h, titulo, valor, subtitulo, color):
    pdf.set_draw_color(205, 212, 224)
    pdf.set_fill_color(248, 250, 252)
    pdf.rect(x, y, w, h, "DF")
    pdf.set_xy(x + 3, y + 3)
    pdf.set_text_color(80, 88, 105)
    pdf.set_font("DejaVu", "B", 6.8)
    pdf.cell(w - 6, 4, titulo.upper(), border=0)
    pdf.set_xy(x + 3, y + 9)
    pdf.set_text_color(*color)
    pdf.set_font("DejaVu", "B", 13)
    pdf.cell(w - 6, 7, valor, border=0)
    pdf.set_xy(x + 3, y + 18)
    pdf.set_text_color(75, 85, 99)
    pdf.set_font("DejaVu", "", 6.8)
    pdf.cell(w - 6, 4, subtitulo, border=0)
    pdf.set_text_color(0, 0, 0)


def _draw_stacked_bar(pdf, x, y, w, h, segmentos):
    pdf.set_draw_color(210, 218, 230)
    pdf.set_fill_color(243, 246, 250)
    pdf.rect(x, y, w, h, "DF")
    cursor = x
    restante = w
    for _, porcentaje, color in segmentos:
        ancho = min(max(float(porcentaje or 0), 0) / 100 * w, restante)
        if ancho <= 0:
            continue
        pdf.set_fill_color(*color)
        pdf.rect(cursor, y, ancho, h, "F")
        cursor += ancho
        restante -= ancho


def _draw_worker_bar(pdf, x, y, w, ocupacion, desplazamiento):
    pdf.set_draw_color(210, 218, 230)
    pdf.set_fill_color(243, 246, 250)
    pdf.rect(x, y, w, 5.5, "DF")

    ancho_ocupacion = min(max(float(ocupacion or 0), 0), 100) / 100 * w
    if ancho_ocupacion > 0:
        pdf.set_fill_color(36, 150, 120)
        pdf.rect(x, y, ancho_ocupacion, 3.2, "F")

    ancho_desplazamiento = min(max(float(desplazamiento or 0), 0), 100) / 100 * w
    if ancho_desplazamiento > 0:
        pdf.set_fill_color(235, 145, 55)
        pdf.rect(x, y + 3.2, ancho_desplazamiento, 2.3, "F")


def _pagina_metricas_comerciales(pdf, datos, margen=12):
    metricas = datos.get("metricas_comerciales")
    if not metricas:
        return

    totales = metricas.get("totales", {})
    medias = metricas.get("medias", {})
    detalle = metricas.get("detalle_trabajadores", [])

    pdf.add_page(orientation="L")
    pdf.set_auto_page_break(auto=False)

    page_w = pdf.w
    content_w = page_w - 2 * margen

    pdf.set_fill_color(18, 42, 68)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("DejaVu", "B", 13)
    pdf.set_xy(0, 0)
    pdf.cell(page_w, 14, "INDICADORES COMERCIALES DE EFICIENCIA", border=0, align="C", fill=True)

    pdf.set_font("DejaVu", "", 8)
    pdf.set_fill_color(42, 82, 112)
    pdf.set_xy(0, 14)
    pdf.cell(
        page_w,
        6,
        f"  Jornada analizada: {totales.get('trabajadores_activos', 0)} trabajadores activos   |"
        f"   Modo: {datos.get('descripcion_modo', 'Planificacion')}   |"
        f"   {metricas.get('nota', '')}",
        border=0,
        align="L",
        fill=True,
    )
    pdf.set_text_color(0, 0, 0)

    card_y = 29
    gap = 5
    card_w = (content_w - 3 * gap) / 4
    cards = [
        (
            "Desplazamiento total",
            _fmt_minutos(totales.get("minutos_desplazamiento", 0)),
            "Entre domicilios semanales",
            (204, 99, 35),
        ),
        (
            "Desplazamiento medio",
            _fmt_minutos(medias.get("minutos_desplazamiento_por_trabajador", 0)),
            "Por trabajador activo",
            (204, 99, 35),
        ),
        (
            "Ocupacion total",
            _fmt_pct(totales.get("porcentaje_ocupacion", 0)),
            "Asistencia + desplazamiento",
            (27, 120, 96),
        ),
        (
            "Ocupacion media",
            _fmt_pct(medias.get("porcentaje_ocupacion", 0)),
            "Media de trabajadores activos",
            (27, 120, 96),
        ),
    ]
    for i, (titulo, valor, subtitulo, color) in enumerate(cards):
        _kpi_card(pdf, margen + i * (card_w + gap), card_y, card_w, 27, titulo, valor, subtitulo, color)

    y = 70
    pdf.set_font("DejaVu", "B", 10)
    pdf.set_text_color(22, 34, 52)
    pdf.set_xy(margen, y)
    pdf.cell(content_w, 6, "Composicion de la jornada semanal usada", border=0)

    bar_x = margen
    bar_y = y + 10
    bar_w = content_w
    bar_h = 13
    _draw_stacked_bar(
        pdf,
        bar_x,
        bar_y,
        bar_w,
        bar_h,
        [
            ("Asistencia", totales.get("porcentaje_asistencia", 0), (45, 156, 130)),
            ("Desplazamiento", totales.get("porcentaje_desplazamiento", 0), (235, 145, 55)),
            ("No ocupado", max(totales.get("porcentaje_no_ocupado", 0), 0), (210, 218, 230)),
        ],
    )
    pdf.set_font("DejaVu", "", 7)
    pdf.set_text_color(55, 65, 81)
    leyenda_y = bar_y + bar_h + 4
    leyenda = [
        ("Asistencia", totales.get("porcentaje_asistencia", 0), _fmt_minutos(totales.get("minutos_asistencia", 0)), (45, 156, 130)),
        ("Desplazamiento", totales.get("porcentaje_desplazamiento", 0), _fmt_minutos(totales.get("minutos_desplazamiento", 0)), (235, 145, 55)),
        ("No ocupado", totales.get("porcentaje_no_ocupado", 0), _fmt_minutos(totales.get("minutos_no_ocupados", 0)), (120, 130, 145)),
    ]
    legend_x = margen
    for etiqueta, porcentaje, minutos, color in leyenda:
        pdf.set_fill_color(*color)
        pdf.rect(legend_x, leyenda_y + 1, 4, 3, "F")
        pdf.set_xy(legend_x + 6, leyenda_y)
        pdf.cell(72, 5, f"{etiqueta}: {_fmt_pct(porcentaje)} ({minutos})", border=0)
        legend_x += 86

    if totales.get("porcentaje_ocupacion", 0) > 100:
        pdf.set_text_color(170, 45, 45)
        pdf.set_xy(margen, leyenda_y + 7)
        pdf.cell(content_w, 5, "Ocupacion superior al 100%: indica sobreocupacion u horas extra.", border=0)
        pdf.set_text_color(0, 0, 0)

    chart_y = 118
    pdf.set_font("DejaVu", "B", 10)
    pdf.set_text_color(22, 34, 52)
    pdf.set_xy(margen, chart_y)
    pdf.cell(content_w, 6, "Ocupacion y desplazamiento por trabajador activo", border=0)

    pdf.set_font("DejaVu", "", 6.7)
    chart_items = sorted(detalle, key=lambda item: item.get("porcentaje_ocupacion", 0), reverse=True)[:8]
    row_y = chart_y + 10
    if not chart_items:
        pdf.set_xy(margen, row_y)
        pdf.cell(content_w, 6, "Sin trabajadores activos suficientes para calcular metricas comerciales.", border=0)
    else:
        name_w = 70
        bar_w = 130
        for item in chart_items:
            nombre = item.get("trabajador", "")[:34]
            ocupacion = item.get("porcentaje_ocupacion", 0)
            desplazamiento = item.get("porcentaje_desplazamiento", 0)
            pdf.set_text_color(35, 45, 60)
            pdf.set_xy(margen, row_y - 0.5)
            pdf.cell(name_w, 6, nombre, border=0)
            _draw_worker_bar(pdf, margen + name_w, row_y, bar_w, ocupacion, desplazamiento)
            pdf.set_xy(margen + name_w + bar_w + 5, row_y - 0.5)
            pdf.cell(55, 6, f"Ocup. {_fmt_pct(ocupacion)} | Despl. {_fmt_pct(desplazamiento)}", border=0)
            row_y += 8

        pdf.set_fill_color(36, 150, 120)
        pdf.rect(margen, row_y + 2, 4, 3, "F")
        pdf.set_fill_color(235, 145, 55)
        pdf.rect(margen + 45, row_y + 2, 4, 3, "F")
        pdf.set_xy(margen + 6, row_y)
        pdf.cell(35, 6, "Ocupacion", border=0)
        pdf.set_xy(margen + 51, row_y)
        pdf.cell(45, 6, "Desplazamiento", border=0)

    _pagina_detalle_metricas_comerciales(pdf, detalle, margen)
    pdf.set_auto_page_break(auto=False)


def _tabla_detalle_metricas_header(pdf, margen, y):
    headers = [
        ("Trabajador", 58),
        ("Jornada", 24),
        ("Asistencia", 26),
        ("Desplaz.", 24),
        ("No ocupado", 28),
        ("% Asist.", 24),
        ("% Despl.", 24),
        ("% Ocup.", 24),
    ]
    pdf.set_font("DejaVu", "B", 7)
    pdf.set_fill_color(220, 228, 240)
    pdf.set_text_color(0, 0, 0)
    pdf.set_xy(margen, y)
    for titulo, ancho in headers:
        pdf.cell(ancho, 6, titulo, border=1, align="C", fill=True)
    pdf.ln()
    return headers


def _pagina_detalle_metricas_comerciales(pdf, detalle, margen=12):
    if not detalle:
        return

    pdf.add_page(orientation="L")
    page_w = pdf.w

    pdf.set_fill_color(18, 42, 68)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("DejaVu", "B", 13)
    pdf.set_xy(0, 0)
    pdf.cell(page_w, 14, "DETALLE COMERCIAL POR TRABAJADOR", border=0, align="C", fill=True)

    y = 25
    headers = _tabla_detalle_metricas_header(pdf, margen, y)
    y = pdf.get_y()
    pdf.set_font("DejaVu", "", 6.8)

    for item in sorted(detalle, key=lambda x: str(x.get("trabajador", ""))):
        if y + 7 > pdf.h - margen:
            pdf.add_page(orientation="L")
            pdf.set_fill_color(18, 42, 68)
            pdf.set_text_color(255, 255, 255)
            pdf.set_font("DejaVu", "B", 13)
            pdf.set_xy(0, 0)
            pdf.cell(page_w, 14, "DETALLE COMERCIAL POR TRABAJADOR", border=0, align="C", fill=True)
            y = 25
            headers = _tabla_detalle_metricas_header(pdf, margen, y)
            y = pdf.get_y()
            pdf.set_font("DejaVu", "", 6.8)

        no_ocupado = item.get("minutos_no_ocupados", 0)
        color = (255, 235, 235) if no_ocupado < 0 else (240, 255, 248)
        pdf.set_fill_color(*color)
        pdf.set_text_color(0, 0, 0)
        pdf.set_x(margen)
        valores = [
            str(item.get("trabajador", ""))[:34],
            _fmt_minutos(item.get("minutos_jornada", 0)),
            _fmt_minutos(item.get("minutos_asistencia", 0)),
            _fmt_minutos(item.get("minutos_desplazamiento", 0)),
            _fmt_minutos(no_ocupado),
            _fmt_pct(item.get("porcentaje_asistencia", 0)),
            _fmt_pct(item.get("porcentaje_desplazamiento", 0)),
            _fmt_pct(item.get("porcentaje_ocupacion", 0)),
        ]
        for valor, (_, ancho) in zip(valores, headers):
            align = "L" if ancho == 58 else "C"
            pdf.cell(ancho, 6, valor, border=1, align=align, fill=True)
        pdf.ln()
        y = pdf.get_y()


def _pagina_resumen(pdf, datos, margen=12):
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=margen)

    pdf.set_fill_color(20, 40, 80)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("DejaVu", "B", 13)
    pdf.set_xy(0, 0)
    pdf.cell(210, 14, "RESUMEN EJECUTIVO DE PLANIFICACION SEMANAL",
             border=0, align="C", fill=True, new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("DejaVu", "", 8)
    pdf.set_fill_color(50, 80, 140)
    pdf.cell(210, 6,
             f"  Generado el {datos.get('fecha','?')}   |"
             f"   {datos.get('total_trabajadores','?')} trabajadores   |"
             f"   {datos.get('total_usuarios','?')} usuarios activos   |"
             f"   {datos.get('descripcion_modo', 'Planificacion')}",
             border=0, align="L", fill=True, new_x="LMARGIN", new_y="NEXT")

    pdf.set_text_color(0, 0, 0)
    pdf.ln(4)
    pdf.set_left_margin(margen)
    pdf.set_right_margin(margen)

    _seccion(pdf, "1. RESULTADOS POR DIA", margen)
    dias = ["lunes", "martes", "miercoles", "jueves", "viernes"]
    col_widths = [32, 22, 22, 22, 26, 28, 34]
    headers = ["Dia", "Total", "Asgnd.", "Sin dir.", "Arrastradas", "Rescatadas", "Estado"]

    pdf.set_font("DejaVu", "B", 7.5)
    pdf.set_fill_color(220, 228, 240)
    pdf.set_x(margen)
    for i, h in enumerate(headers):
        pdf.cell(col_widths[i], 5.5, h, border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_font("DejaVu", "", 7.5)
    total_t, total_a = 0, 0
    for dia in dias:
        r = datos["resumen_dias"].get(dia)
        if not r:
            continue
        sin_c = len(r.get("sin_coord", []))
        omit = len(r.get("omitidas", []))
        rescatd = r.get("rescatadas", 0)
        ok = r["asignadas"] == r["total"]
        estado = "OK" if ok else ("Parcial" if r["asignadas"] > 0 else "FALLO")
        color = (220, 240, 220) if ok else (255, 240, 200) if r["asignadas"] > 0 else (255, 210, 210)

        pdf.set_fill_color(*color)
        pdf.set_x(margen)
        vals = [dia.capitalize(), str(r["total"]), str(r["asignadas"]), str(sin_c), str(omit), str(rescatd), estado]
        for i, v in enumerate(vals):
            pdf.cell(col_widths[i], 5.5, v, border=1, align="C", fill=True)
        pdf.ln()
        total_t += r["total"]
        total_a += r["asignadas"]

    pdf.set_fill_color(200, 215, 240)
    pdf.set_font("DejaVu", "B", 7.5)
    pdf.set_x(margen)
    totales = ["TOTAL", str(total_t), str(total_a), "", "", "", ""]
    for i, v in enumerate(totales):
        pdf.cell(col_widths[i], 5.5, v, border=1, align="C", fill=True)
    pdf.ln(8)

    arrastres = datos.get("arrastres", [])
    _seccion(pdf, f"2. VISITAS ARRASTRADAS ENTRE DIAS ({len(arrastres)} incidencias)", margen)
    if arrastres:
        pdf.set_font("DejaVu", "B", 7.5)
        pdf.set_fill_color(220, 228, 240)
        pdf.set_x(margen)
        for hdr, w in [("Usuario", 80), ("Dia de fallo original", 40), ("Restricción trabajador", 66)]:
            pdf.cell(w, 5.5, hdr, border=1, align="C", fill=True)
        pdf.ln()
        pdf.set_font("DejaVu", "", 7.5)
        for nombre, dia_orig, trab in arrastres:
            _check_salto(pdf, 6, margen)
            pdf.set_x(margen)
            pdf.cell(80, 5.5, nombre[:38], border=1, align="L")
            pdf.cell(40, 5.5, dia_orig.capitalize(), border=1, align="C")
            pdf.cell(66, 5.5, (trab or "-")[:35], border=1, align="L")
            pdf.ln()
    else:
        pdf.set_font("DejaVu", "", 8)
        pdf.set_x(margen)
        pdf.cell(0, 5.5, "  Ninguna visita necesito ser arrastrada durante la planificacion.", border=0)
        pdf.ln()
    pdf.ln(5)

    irrecuperables = datos.get("rescate_info", [])
    _seccion(pdf, f"3. VISITAS IRRECUPERABLES - REQUIEREN ATENCION MANUAL ({len(irrecuperables)})", margen)
    if irrecuperables:
        pdf.set_font("DejaVu", "B", 7.5)
        pdf.set_fill_color(255, 200, 200)
        pdf.set_x(margen)
        for hdr, w in [("Usuario", 80), ("Primer dia de fallo", 40), ("Restricción trabajador", 66)]:
            pdf.cell(w, 5.5, hdr, border=1, align="C", fill=True)
        pdf.ln()
        pdf.set_font("DejaVu", "", 7.5)
        for nombre, dia_orig, trab in irrecuperables:
            _check_salto(pdf, 6, margen)
            pdf.set_x(margen)
            pdf.set_fill_color(255, 235, 235)
            pdf.cell(80, 5.5, nombre[:38], border=1, align="L", fill=True)
            pdf.cell(40, 5.5, dia_orig.capitalize(), border=1, align="C", fill=True)
            pdf.cell(66, 5.5, (trab or "-")[:35], border=1, align="L", fill=True)
            pdf.ln()
    else:
        pdf.set_font("DejaVu", "", 8)
        pdf.set_x(margen)
        pdf.cell(0, 5.5, "  Todas las visitas han sido asignadas (algunas via pase de rescate si fue necesario).", border=0)
        pdf.ln()
    pdf.ln(5)

    horas_extra = datos.get("horas_extra", {})
    _check_salto(pdf, 30, margen)
    _seccion(pdf, f"4. TRABAJADORES CON HORAS EXTRA ({len(horas_extra)} trabajadores afectados)", margen)
    if horas_extra:
        dias_cols = ["lunes", "martes", "miercoles", "jueves", "viernes"]
        col_w_trab = 75
        col_w_dia = 18
        col_w_tot = 22

        pdf.set_font("DejaVu", "B", 7.5)
        pdf.set_fill_color(220, 228, 240)
        pdf.set_x(margen)
        pdf.cell(col_w_trab, 5.5, "Trabajador", border=1, align="C", fill=True)
        for d in dias_cols:
            pdf.cell(col_w_dia, 5.5, DIAS_LABEL[d], border=1, align="C", fill=True)
        pdf.cell(col_w_tot, 5.5, "Total min", border=1, align="C", fill=True)
        pdf.ln()

        pdf.set_font("DejaVu", "", 7.5)
        for trab, dias_dict in sorted(horas_extra.items()):
            _check_salto(pdf, 6, margen)
            total_min = sum(dias_dict.values())
            pdf.set_x(margen)
            pdf.set_fill_color(255, 248, 220)
            pdf.cell(col_w_trab, 5.5, trab[:36], border=1, align="L", fill=True)
            for d in dias_cols:
                val = dias_dict.get(d, 0)
                pdf.cell(col_w_dia, 5.5, str(val) if val else "-", border=1, align="C", fill=True)
            pdf.cell(col_w_tot, 5.5, str(total_min), border=1, align="C", fill=True)
            pdf.ln()
    else:
        pdf.set_font("DejaVu", "", 8)
        pdf.set_x(margen)
        pdf.cell(0, 5.5, "  Ningun trabajador requirio horas extra esta semana.", border=0)
        pdf.ln()
    pdf.ln(5)

    sin_coord = datos.get("sin_coord", [])
    _check_salto(pdf, 20, margen)
    _seccion(pdf, f"5. DIRECCIONES NO ENCONTRADAS EN EL MAPA ({len(sin_coord)})", margen)
    if sin_coord:
        pdf.set_font("DejaVu", "B", 7.5)
        pdf.set_fill_color(255, 230, 200)
        pdf.set_x(margen)
        pdf.cell(60, 5.5, "Usuario", border=1, align="C", fill=True)
        pdf.cell(126, 5.5, "Direccion en el CSV", border=1, align="C", fill=True)
        pdf.ln()
        pdf.set_font("DejaVu", "", 7.5)
        for nombre, direccion in sin_coord:
            _check_salto(pdf, 6, margen)
            pdf.set_x(margen)
            pdf.cell(60, 5.5, nombre[:28], border=1, align="L")
            pdf.cell(126, 5.5, direccion[:60], border=1, align="L")
            pdf.ln()
    else:
        pdf.set_font("DejaVu", "", 8)
        pdf.set_x(margen)
        pdf.cell(0, 5.5, "  Todas las direcciones fueron geocodificadas correctamente.", border=0)
        pdf.ln()

    stats_trab = datos.get("stats_trabajadores", {})
    _check_salto(pdf, 30, margen)
    _seccion(pdf, f"6. ESTADISTICAS POR TRABAJADOR ({len(stats_trab)} con visitas asignadas)", margen)
    if stats_trab:
        CW6 = [55, 15, 20, 22, 16, 14, 18, 26]
        hdrs6 = ["Trabajador", "Visitas", "Min visita", "Min jornada", "% Util", "Dias", "Extra", "Horario Resp."]
        pdf.set_font("DejaVu", "B", 7)
        pdf.set_fill_color(220, 228, 240)
        pdf.set_x(margen)
        for h, w in zip(hdrs6, CW6):
            pdf.cell(w, 5.5, h, border=1, align="C", fill=True)
        pdf.ln()

        horas_extra_flat = {tid: sum(dias_dict.values()) for tid, dias_dict in datos.get("horas_extra", {}).items()}
        pdf.set_font("DejaVu", "", 7)
        for tid, st in sorted(stats_trab.items(), key=lambda x: str(x[1].get("nombre", x[0]))):
            _check_salto(pdf, 6, margen)
            min_vis = st.get("minutos_visitas", 0)
            min_jorn = st.get("minutos_jornada", 0)
            pct_util = round(min_vis / min_jorn * 100) if min_jorn else 0
            extras = horas_extra_flat.get(tid, 0)
            n_dias = len(st.get("dias_trabajados", []))
            horario_respetado = "Si" if extras == 0 else f"No (+{extras}m)"
            color = (255, 235, 235) if pct_util > 100 or extras > 0 else (240, 255, 240) if pct_util >= 70 else (255, 248, 220)
            pdf.set_fill_color(*color)
            pdf.set_x(margen)
            vals = [str(st.get("nombre", tid))[:30], str(st.get("n_visitas", 0)), str(min_vis), str(min_jorn), f"{pct_util}%", str(n_dias), str(extras), horario_respetado]
            for v, w in zip(vals, CW6):
                pdf.cell(w, 5.5, v, border=1, align="C", fill=True)
            pdf.ln()

    stats_usr = datos.get("stats_usuarios", {})
    min_plan_usr = datos.get("minutos_planificados_usuario", {})
    restr_usr = datos.get("restricciones_usuarios", {})
    sin_visita = datos.get("usuarios_sin_visita", [])

    def fmt_hm(m):
        if not m:
            return "0h 0m"
        return f"{m//60}h {m%60}m"

    _check_salto(pdf, 30, margen)
    _seccion(pdf, f"7. ESTADISTICAS POR USUARIO ({len(stats_usr)} atendidos" + (f", {len(sin_visita)} SIN NINGUNA VISITA" if sin_visita else "") + ")", margen)

    if sin_visita:
        pdf.set_font("DejaVu", "B", 7.5)
        pdf.set_text_color(180, 0, 0)
        pdf.set_x(margen)
        pdf.cell(0, 5, f"  URGENTE: {len(sin_visita)} usuario(s) sin ninguna visita asignada esta semana:", border=0)
        pdf.set_text_color(0, 0, 0)
        pdf.ln()
        pdf.set_font("DejaVu", "", 7.5)
        for nom in sin_visita:
            _check_salto(pdf, 5.5, margen)
            pdf.set_x(margen + 4)
            pdf.cell(0, 5.5, f"- {nom}", border=0)
            pdf.ln()
        pdf.ln(3)

    if stats_usr:
        CW7 = [40, 48, 18, 18, 18, 22, 22]
        hdrs7 = ["Usuario", "Trabajadores Asist.", "Regla Trab.", "Continuidad", "Fuera Vent.", "Asist. Recibida", "Asist. Planific."]
        pdf.set_font("DejaVu", "B", 6.5)
        pdf.set_fill_color(220, 228, 240)
        pdf.set_x(margen)
        for h, w in zip(hdrs7, CW7):
            pdf.cell(w, 5.5, h, border=1, align="C", fill=True)
        pdf.ln()

        pdf.set_font("DejaVu", "", 6.5)
        for usuario_id, su in sorted(stats_usr.items(), key=lambda item: str(item[1].get("display_name", item[0]))):
            _check_salto(pdf, 6, margen)
            min_recibidos = su.get("minutos_total", 0)
            min_planificados = min_plan_usr.get(usuario_id, 0)
            restr_data = restr_usr.get(usuario_id, {})
            tipo_restr = restr_data.get("tipo_restriccion", "none")
            trab_fijos = restr_data.get("trabajadores_fijos") or []
            trab_preferidos = restr_data.get("trabajadores_preferidos") or []
            trabs_asist = [str(t) for t in su.get("trabajadores", [])]
            trab_str = " | ".join(trabs_asist)

            if tipo_restr == "hard" and trab_fijos:
                regla = "Hard OK" if all(str(t) in [str(x) for x in trab_fijos] for t in trabs_asist) else "Hard NO"
            elif trab_preferidos:
                regla = "Pref. OK" if all(str(t) in [str(x) for x in trab_preferidos] for t in trabs_asist) else "Pref. X"
            else:
                regla = "N/A"

            continuidad = "1 trab." if len(trabs_asist) <= 1 else f"{len(trabs_asist)} trab."
            fuera_vent = su.get("fuera_ventana", 0)
            color = (255, 248, 220)
            if regla in {"Hard NO", "Pref. X"} or min_recibidos < min_planificados:
                color = (255, 210, 210)
            elif fuera_vent > 0 or len(trabs_asist) > 1:
                color = (255, 240, 200)
            else:
                color = (240, 255, 240)

            display_name = su.get("display_name") or restr_data.get("display_name") or str(usuario_id)
            pdf.set_fill_color(*color)
            pdf.set_x(margen)
            vals = [
                display_name[:22],
                trab_str[:30],
                regla,
                continuidad,
                str(fuera_vent),
                fmt_hm(min_recibidos),
                fmt_hm(min_planificados),
            ]
            for v, w in zip(vals, CW7):
                pdf.cell(w, 5.5, v, border=1, align="C", fill=True)
            pdf.ln()

    pdf.set_auto_page_break(auto=False)


def crear_pdf_horarios(calendario_trabajadores, ruta_salida="planificacion_semanal.pdf", datos_resumen=None):
    pdf = GeneradorPDF(orientation="L", unit="mm", format="A4")
    pdf.add_font("DejaVu", "", FUENTE_NORMAL)
    pdf.add_font("DejaVu", "B", FUENTE_NEGRITA)
    pdf.set_auto_page_break(auto=False)

    if datos_resumen:
        _pagina_resumen(pdf, datos_resumen)
        _pagina_metricas_comerciales(pdf, datos_resumen)
        pdf.set_auto_page_break(auto=False)

    MARGEN = 8
    TITLE_H = 6
    NAME_LINE_H = 6
    DAY_H = 7
    PADDING = 1.5
    LINE_H = 3.8
    FONT_CONTENT = 7

    dias_semana = ["lunes", "martes", "miercoles", "jueves", "viernes"]

    for trabajador, dias in calendario_trabajadores.items():
        pdf.add_page(orientation="L")
        content_w = pdf.w - 2 * MARGEN
        col_w = content_w / len(dias_semana)
        # Medir con la misma fuente y ancho que se usarán al dibujar. Contar
        # saltos explícitos no basta: una sola dirección puede ocupar varias líneas.
        pdf.set_font("DejaVu", "B", 12)
        nombre_lineas = pdf.multi_cell(
            content_w, NAME_LINE_H, f"Agenda de: {trabajador}",
            dry_run=True, output=MethodReturnValue.LINES,
        )
        name_h = max(8, len(nombre_lineas) * NAME_LINE_H)
        y_dias = MARGEN + TITLE_H + name_h
        y_content = y_dias + DAY_H
        content_h = pdf.h - y_content - MARGEN
        lineas_por_pagina = int((content_h - 2 * PADDING) // LINE_H)
        if lineas_por_pagina < 1:
            raise ValueError("El nombre del trabajador es demasiado largo para la cabecera de la agenda.")

        pdf.set_font("DejaVu", "", FONT_CONTENT)
        lineas_dias = {
            dia: pdf.multi_cell(
                col_w - 2 * PADDING, LINE_H,
                dias.get(dia, "Dia Libre / Sin asignaciones"),
                dry_run=True, output=MethodReturnValue.LINES,
            )
            for dia in dias_semana
        }
        max_lineas = max(len(lineas) for lineas in lineas_dias.values())
        total_paginas = max(1, (max_lineas + lineas_por_pagina - 1) // lineas_por_pagina)

        for pagina in range(total_paginas):
            if pagina:
                pdf.add_page(orientation="L")
            pdf.set_text_color(0, 0, 0)
            pdf.set_font("DejaVu", "B", 10)
            pdf.set_xy(MARGEN, MARGEN)
            titulo = "Informe de Planificacion Semanal de Asistencia"
            if total_paginas > 1:
                titulo += f" — {pagina + 1}/{total_paginas}"
            pdf.cell(content_w, TITLE_H, titulo, border=0, align="C")

            pdf.set_font("DejaVu", "B", 12)
            for indice, linea in enumerate(nombre_lineas):
                pdf.set_xy(MARGEN, MARGEN + TITLE_H + indice * NAME_LINE_H)
                pdf.cell(content_w, NAME_LINE_H, linea, border=0, align="L")

            pdf.set_font("DejaVu", "B", 9)
            for i, dia in enumerate(dias_semana):
                x = MARGEN + i * col_w
                pdf.set_xy(x, y_dias)
                pdf.cell(col_w, DAY_H, dia.capitalize(), border=1, align="C")

            pdf.set_font("DejaVu", "", FONT_CONTENT)
            inicio = pagina * lineas_por_pagina
            for i, dia in enumerate(dias_semana):
                x = MARGEN + i * col_w
                pdf.rect(x, y_content, col_w, content_h)
                # Cada día continúa en su misma columna en las páginas siguientes.
                # No se descartan visitas ni se sustituyen por puntos suspensivos.
                for indice, linea in enumerate(lineas_dias[dia][inicio:inicio + lineas_por_pagina]):
                    pdf.set_xy(x + PADDING, y_content + PADDING + indice * LINE_H)
                    pdf.cell(col_w - 2 * PADDING, LINE_H, linea, border=0, align="L")

    pdf.output(ruta_salida)
