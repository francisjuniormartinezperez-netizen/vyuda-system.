from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
import sqlite3

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from data_layer import InventoryRepository
from reporting import excel_bytes, pdf_bytes
from ui_components import (
    detail_strip,
    empty_state,
    load_css,
    metric_card,
    page_header,
    queue_card,
    section_heading,
    sidebar_brand,
    sidebar_profile,
    status_badge,
    stock_row,
)


ROOT = Path(__file__).resolve().parent
STATIONS = ["Parrilla", "Pasta", "Pantry", "Freidor", "Repostería", "Bar", "Caja", "Administración", "Otro"]
SHIFTS = ["Mañana", "Tarde", "Noche", "Evento"]
PRIORITIES = ["Normal", "Urgente", "Evento", "Reposición"]
PAGES = [
    "Resumen", "Nueva requisición", "Centro de despacho", "Inventario",
    "Reportes", "Trazabilidad", "Administración",
]

st.set_page_config(
    page_title="Vyuda System | Operaciones",
    page_icon="S",
    layout="wide",
    initial_sidebar_state="expanded",
    menu_items={"About": "Vyuda System · Gestión profesional de requisiciones e inventario."},
)
load_css(ROOT / "static" / "app.css")


@st.cache_resource
def repository() -> InventoryRepository:
    repo = InventoryRepository(ROOT / "data" / "vyuda_system.db")
    repo.import_master_if_empty(ROOT / "MAESTRO DE PRODUCTOS.xlsx")
    return repo


def navigate(page_name: str) -> None:
    st.session_state.page = page_name
    st.rerun()


def chart_layout(fig, height: int = 310):
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=8, t=12, b=8),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="DM Sans", color="#475467", size=11),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        hoverlabel=dict(bgcolor="#101828", font_color="white"),
    )
    fig.update_xaxes(showgrid=False, zeroline=False)
    fig.update_yaxes(gridcolor="#eef2f6", zeroline=False)
    return fig


def format_datetime_column(data: pd.DataFrame, column: str = "FECHA") -> pd.DataFrame:
    result = data.copy()
    if column in result:
        result[column] = pd.to_datetime(result[column], errors="coerce")
    return result


repo = repository()
st.session_state.setdefault("cart", [])
st.session_state.setdefault("page", "Resumen")
st.session_state.setdefault("current_user", "Encargado de operaciones")
st.session_state.setdefault("current_role", "Administrador")
if st.session_state.page not in PAGES:
    st.session_state.page = "Resumen"

with st.sidebar:
    sidebar_brand()
    page = st.radio(
        "Navegación",
        PAGES,
        index=PAGES.index(st.session_state.page),
        label_visibility="collapsed",
    )
    st.session_state.page = page
    st.divider()
    with st.expander("Sesión de trabajo", expanded=False):
        st.session_state.current_user = st.text_input(
            "Nombre del usuario",
            value=st.session_state.current_user,
            key="sidebar_user_input",
        ).strip() or "Usuario"
        st.session_state.current_role = st.selectbox(
            "Rol operativo",
            ["Administrador", "Almacén", "Solicitante", "Gerencia"],
            index=["Administrador", "Almacén", "Solicitante", "Gerencia"].index(st.session_state.current_role),
        )
    sidebar_profile(st.session_state.current_user, st.session_state.current_role)


if page == "Resumen":
    page_header(
        "Centro de operaciones",
        "Visibilidad diaria de requisiciones, cumplimiento e inventario.",
        "Resumen ejecutivo",
    )
    metrics = repo.dashboard()
    metric_columns = st.columns(5)
    with metric_columns[0]:
        metric_card("Requisiciones hoy", metrics["today"], "Solicitudes registradas", "#155eef", "#eff4ff")
    with metric_columns[1]:
        metric_card("Pendientes", metrics["pending"], "Requieren atención", "#b54708", "#fff7ed")
    with metric_columns[2]:
        metric_card("Completadas hoy", metrics["completed"], "Despachos finalizados", "#067647", "#ecfdf3")
    with metric_columns[3]:
        metric_card("Cumplimiento", f"{metrics['fulfillment']:.0f}%", "Solicitado vs. entregado", "#7f56d9", "#f4f3ff")
    with metric_columns[4]:
        metric_card("Stock crítico", metrics["critical"], "En mínimo o agotado", "#b42318", "#fef3f2")

    report = repo.analytics((date.today() - timedelta(days=30)).isoformat(), date.today().isoformat())
    recent = repo.recent_requisitions()
    critical = repo.critical_products()

    st.write("")
    left, right = st.columns([1.55, 1], gap="large")
    with left:
        with st.container(border=True):
            section_heading("Consumo por estación", "Cantidad despachada durante los últimos 30 días", "30 días")
            if report.empty or report["DESPACHADO"].sum() <= 0:
                empty_state(
                    "Aún no hay consumo registrado",
                    "El gráfico se completará automáticamente con los primeros despachos.",
                )
            else:
                station = (
                    report.groupby("ESTACION", as_index=False)["DESPACHADO"]
                    .sum()
                    .sort_values("DESPACHADO", ascending=True)
                )
                fig = px.bar(
                    station,
                    x="DESPACHADO",
                    y="ESTACION",
                    orientation="h",
                    color_discrete_sequence=["#155eef"],
                    labels={"DESPACHADO": "Cantidad despachada", "ESTACION": ""},
                )
                fig.update_traces(marker_cornerradius=5, hovertemplate="<b>%{y}</b><br>%{x:g} despachado<extra></extra>")
                st.plotly_chart(chart_layout(fig), use_container_width=True, config={"displayModeBar": False})

        with st.container(border=True):
            section_heading("Actividad reciente", "Últimas requisiciones creadas en el sistema")
            if recent.empty:
                empty_state(
                    "Sin requisiciones todavía",
                    "Crea la primera solicitud para comenzar el historial operativo.",
                )
            else:
                for _, row in recent.iterrows():
                    queue_card(row)
    with right:
        with st.container(border=True):
            section_heading("Inventario crítico", "Productos que requieren reposición", f"{metrics['critical']} alertas")
            if critical.empty:
                empty_state("Inventario saludable", "Ningún producto está por debajo del mínimo.")
            else:
                for _, row in critical.iterrows():
                    stock_row(row)
                st.write("")
                if st.button("Revisar inventario completo", use_container_width=True):
                    navigate("Inventario")

        with st.container(border=True):
            section_heading("Acciones rápidas", "Atajos para la operación diaria")
            if st.button("Crear nueva requisición", type="primary", use_container_width=True):
                navigate("Nueva requisición")
            if st.button("Abrir centro de despacho", use_container_width=True):
                navigate("Centro de despacho")
            if st.button("Generar reporte gerencial", use_container_width=True):
                navigate("Reportes")

elif page == "Nueva requisición":
    page_header(
        "Nueva requisición",
        "Registra una solicitud clara, completa y lista para despacho.",
        "Solicitudes",
    )
    all_products = repo.products()
    form_column, cart_column = st.columns([1.45, .75], gap="large")

    with form_column:
        with st.container(border=True):
            section_heading("Información de la solicitud", "Identifica responsable, estación y nivel de atención")
            row1 = st.columns(4)
            requester = row1[0].text_input("Solicitante", placeholder="Nombre y apellido")
            station = row1[1].selectbox("Estación", STATIONS)
            shift = row1[2].selectbox("Turno", SHIFTS)
            priority = row1[3].selectbox("Prioridad", PRIORITIES)
            comment = st.text_area(
                "Observaciones",
                placeholder="Motivo, evento relacionado o instrucciones para almacén",
                height=82,
            )

        with st.container(border=True):
            section_heading("Agregar productos", "Busca por nombre, categoría o almacén")
            filters = st.columns([1, 1, 1.4])
            warehouse = filters[0].selectbox(
                "Almacén",
                ["Todos"] + sorted(all_products["ALMACEN"].unique().tolist()),
            )
            categories = repo.products(warehouse=warehouse)["CATEGORIA"].dropna().unique().tolist()
            category = filters[1].selectbox("Categoría", ["Todas"] + sorted(x for x in categories if x))
            search = filters[2].text_input("Buscar", placeholder="Ej. churrasco, whisky, lácteos")
            products = repo.products(search, warehouse, category)

            if products.empty:
                empty_state("No encontramos productos", "Prueba con otro nombre o cambia los filtros.")
            else:
                labels = products.apply(
                    lambda row: f"{row['PRODUCTO']} · {row['UNIDAD']} · {row['ALMACEN']}",
                    axis=1,
                ).tolist()
                selected_label = st.selectbox("Producto", labels)
                selected_product = products.iloc[labels.index(selected_label)]
                detail_strip([
                    ("Existencia", f"{selected_product['STOCK']:g} {selected_product['UNIDAD']}"),
                    ("Stock mínimo", f"{selected_product['STOCK_MINIMO']:g}"),
                    ("Almacén", str(selected_product["ALMACEN"])),
                    ("Categoría", str(selected_product["CATEGORIA"]) or "Sin categoría"),
                ])
                quantity_column, action_column = st.columns([1, 2])
                quantity = quantity_column.number_input("Cantidad solicitada", min_value=0.01, value=1.0, step=1.0)
                action_column.write("")
                action_column.write("")
                if action_column.button("Agregar a la requisición", type="primary", use_container_width=True):
                    existing = next(
                        (item for item in st.session_state.cart if item["id"] == int(selected_product["id"])),
                        None,
                    )
                    if existing:
                        existing["quantity"] += float(quantity)
                    else:
                        st.session_state.cart.append({
                            "id": int(selected_product["id"]),
                            "product": selected_product["PRODUCTO"],
                            "unit": selected_product["UNIDAD"],
                            "warehouse": selected_product["ALMACEN"],
                            "quantity": float(quantity),
                        })
                    st.toast("Producto agregado a la requisición.")
                    st.rerun()

    with cart_column:
        with st.container(border=True):
            section_heading(
                "Resumen de requisición",
                "Productos listos para enviar",
                f"{len(st.session_state.cart)} productos",
            )
            if not st.session_state.cart:
                empty_state(
                    "La requisición está vacía",
                    "Selecciona productos desde el panel izquierdo.",
                )
            else:
                total_units = sum(item["quantity"] for item in st.session_state.cart)
                for index, item in enumerate(st.session_state.cart):
                    item_col, remove_col = st.columns([5, 1])
                    item_col.markdown(
                        f"**{item['product']}**  \n"
                        f"<span style='color:#667085;font-size:12px'>{item['quantity']:g} "
                        f"{item['unit']} · {item['warehouse']}</span>",
                        unsafe_allow_html=True,
                    )
                    if remove_col.button("×", key=f"remove_cart_{item['id']}", help="Quitar producto"):
                        st.session_state.cart.pop(index)
                        st.rerun()
                    st.divider()

                detail_strip([
                    ("Productos", str(len(st.session_state.cart))),
                    ("Cantidad total", f"{total_units:g}"),
                ])
                can_send = bool(requester.strip()) and bool(st.session_state.cart)
                if st.button(
                    "Enviar a almacén",
                    type="primary",
                    disabled=not can_send,
                    use_container_width=True,
                ):
                    req_id = repo.create_requisition(
                        {
                            "requester": requester,
                            "station": station,
                            "shift": shift,
                            "priority": priority,
                            "comment": comment,
                        },
                        st.session_state.cart,
                    )
                    st.session_state.cart = []
                    st.success(f"Requisición {req_id} enviada correctamente.")
                if not can_send:
                    st.caption("Indica el solicitante para habilitar el envío.")
                if st.button("Vaciar requisición", use_container_width=True):
                    st.session_state.cart = []
                    st.rerun()

elif page == "Centro de despacho":
    page_header(
        "Centro de despacho",
        "Prioriza, prepara y confirma entregas con control de inventario.",
        "Almacén",
    )
    queue = repo.requisition_queue()
    if queue.empty:
        with st.container(border=True):
            empty_state(
                "La cola está al día",
                "No existen requisiciones pendientes, parciales o en proceso.",
            )
    else:
        queue_column, detail_column = st.columns([.72, 1.28], gap="large")
        with queue_column:
            with st.container(border=True):
                section_heading("Cola activa", "Ordenada por prioridad y antigüedad", f"{len(queue)} solicitudes")
                for _, row in queue.iterrows():
                    queue_card(row)
                req_id = st.selectbox(
                    "Seleccionar requisición",
                    queue["ID"].tolist(),
                    format_func=lambda value: (
                        f"{value} · {queue.loc[queue.ID.eq(value), 'ESTACION'].iloc[0]}"
                    ),
                )

        with detail_column:
            requisition, detail = repo.requisition_detail(req_id)
            with st.container(border=True):
                heading_col, badge_col = st.columns([4, 1])
                heading_col.markdown(f"### {req_id}")
                badge_col.markdown(status_badge(requisition["status"]), unsafe_allow_html=True)
                detail_strip([
                    ("Solicitante", requisition["requester"]),
                    ("Estación", requisition["station"]),
                    ("Turno", requisition["shift"]),
                    ("Prioridad", requisition["priority"]),
                ])
                if requisition["comment"]:
                    st.info(requisition["comment"])

                operator = st.text_input(
                    "Responsable del despacho",
                    value=st.session_state.current_user,
                    key=f"operator_{req_id}",
                )
                note = st.text_area(
                    "Nota de despacho",
                    value=requisition["dispatch_note"],
                    placeholder="Faltantes, sustituciones o instrucciones de entrega",
                    height=75,
                    key=f"note_{req_id}",
                )
                if requisition["status"] == "Pendiente":
                    if st.button(
                        "Iniciar preparación",
                        disabled=not operator.strip(),
                        use_container_width=True,
                    ):
                        repo.start_requisition(req_id, operator)
                        st.toast("La requisición pasó a En proceso.")
                        st.rerun()

                st.markdown("#### Productos por entregar")
                quantities: dict[int, float] = {}
                for _, item in detail.iterrows():
                    with st.container(border=True):
                        product_col, stock_col, quantity_col = st.columns([2.5, 1, 1])
                        product_col.markdown(
                            f"**{item['PRODUCTO']}**  \n"
                            f"<span style='color:#667085;font-size:12px'>"
                            f"{item['ALMACEN']} · solicitado {item['SOLICITADO']:g} {item['UNIDAD']}</span>",
                            unsafe_allow_html=True,
                        )
                        stock_col.metric("Disponible", f"{item['STOCK']:g}")
                        quantities[int(item["id"])] = quantity_col.number_input(
                            "Entregar",
                            min_value=0.0,
                            max_value=float(item["SOLICITADO"]),
                            value=min(
                                float(item["SOLICITADO"]),
                                float(item["STOCK"]) + float(item["DESPACHADO"]),
                            ),
                            key=f"dispatch_{req_id}_{item['id']}",
                        )
                if st.button(
                    "Confirmar despacho y actualizar inventario",
                    type="primary",
                    disabled=not operator.strip(),
                    use_container_width=True,
                ):
                    try:
                        status = repo.dispatch(req_id, quantities, operator, note)
                        st.success(f"Despacho registrado. Estado resultante: {status}.")
                        st.rerun()
                    except ValueError as error:
                        st.error(str(error))

elif page == "Inventario":
    page_header(
        "Control de inventario",
        "Consulta existencias, detecta faltantes y documenta ajustes.",
        "Inventario",
    )
    products = repo.products()
    products["NIVEL"] = products.apply(
        lambda row: "Agotado"
        if row.STOCK <= 0
        else ("Crítico" if row.STOCK <= row.STOCK_MINIMO else "Disponible"),
        axis=1,
    )
    critical = products[products["NIVEL"].isin(["Agotado", "Crítico"])]
    inventory_metrics = st.columns(4)
    with inventory_metrics[0]:
        metric_card("Productos activos", len(products), "Catálogo operativo")
    with inventory_metrics[1]:
        metric_card("Stock crítico", len(critical), "Requiere reposición", "#b54708", "#fff7ed")
    with inventory_metrics[2]:
        metric_card("Agotados", int((products["NIVEL"] == "Agotado").sum()), "Sin existencia", "#b42318", "#fef3f2")
    with inventory_metrics[3]:
        metric_card("Almacenes", products["ALMACEN"].nunique(), "Ubicaciones activas", "#7f56d9", "#f4f3ff")

    st.write("")
    stock_tab, adjust_tab = st.tabs(["Existencias", "Registrar ajuste"])
    with stock_tab:
        with st.container(border=True):
            section_heading("Existencias actuales", "Filtra y revisa el estado del catálogo")
            filters = st.columns([1, 1, 1.5, .8])
            warehouse_filter = filters[0].selectbox(
                "Almacén",
                ["Todos"] + sorted(products["ALMACEN"].unique().tolist()),
                key="inventory_warehouse",
            )
            level_filter = filters[1].selectbox(
                "Estado",
                ["Todos", "Disponible", "Crítico", "Agotado"],
            )
            inventory_search = filters[2].text_input("Buscar producto", placeholder="Nombre o categoría")
            only_below = filters[3].toggle("Solo alertas")

            view = products.copy()
            if warehouse_filter != "Todos":
                view = view[view["ALMACEN"].eq(warehouse_filter)]
            if level_filter != "Todos":
                view = view[view["NIVEL"].eq(level_filter)]
            if inventory_search:
                term = inventory_search.casefold()
                view = view[
                    view["PRODUCTO"].str.casefold().str.contains(term, na=False)
                    | view["CATEGORIA"].str.casefold().str.contains(term, na=False)
                ]
            if only_below:
                view = view[view["NIVEL"].isin(["Crítico", "Agotado"])]

            st.dataframe(
                view[["ALMACEN", "CATEGORIA", "PRODUCTO", "UNIDAD", "STOCK", "STOCK_MINIMO", "NIVEL"]],
                use_container_width=True,
                hide_index=True,
                height=500,
                column_config={
                    "ALMACEN": "Almacén",
                    "CATEGORIA": "Categoría",
                    "PRODUCTO": st.column_config.TextColumn("Producto", width="large"),
                    "UNIDAD": "Unidad",
                    "STOCK": st.column_config.NumberColumn("Existencia", format="%.2f"),
                    "STOCK_MINIMO": st.column_config.NumberColumn("Mínimo", format="%.2f"),
                    "NIVEL": "Estado",
                },
            )

    with adjust_tab:
        with st.container(border=True):
            section_heading("Ajuste de existencia", "Toda modificación quedará registrada en trazabilidad")
            selected_id = st.selectbox(
                "Producto",
                products["id"].tolist(),
                format_func=lambda product_id: (
                    f"{products.loc[products.id.eq(product_id), 'PRODUCTO'].iloc[0]} · "
                    f"{products.loc[products.id.eq(product_id), 'ALMACEN'].iloc[0]}"
                ),
            )
            selected = products[products.id.eq(selected_id)].iloc[0]
            detail_strip([
                ("Existencia actual", f"{selected['STOCK']:g} {selected['UNIDAD']}"),
                ("Stock mínimo", f"{selected['STOCK_MINIMO']:g}"),
                ("Almacén", selected["ALMACEN"]),
                ("Estado", selected["NIVEL"]),
            ])
            adjust_columns = st.columns(2)
            new_stock = adjust_columns[0].number_input(
                "Nueva existencia",
                min_value=0.0,
                value=float(selected["STOCK"]),
            )
            responsible = adjust_columns[1].text_input(
                "Responsable",
                value=st.session_state.current_user,
            )
            reason = st.text_area(
                "Motivo obligatorio",
                placeholder="Conteo físico, recepción, merma, corrección...",
                height=90,
            )
            if st.button(
                "Registrar ajuste de inventario",
                type="primary",
                disabled=not responsible.strip() or not reason.strip(),
            ):
                repo.adjust_stock(int(selected_id), new_stock, responsible, reason)
                st.success("Ajuste registrado con trazabilidad.")
                st.rerun()

elif page == "Reportes":
    page_header(
        "Reportes gerenciales",
        "Analiza consumo, cumplimiento y comportamiento de la operación.",
        "Analítica",
    )
    with st.container(border=True):
        section_heading("Filtros del reporte", "Define el período y los criterios de análisis")
        filter_row = st.columns(3)
        date_from = filter_row[0].date_input("Desde", date.today() - timedelta(days=30))
        date_to = filter_row[1].date_input("Hasta", date.today())
        station_filter = filter_row[2].selectbox("Estación", ["Todas"] + STATIONS)
        search_row = st.columns(2)
        product_filter = search_row[0].text_input("Producto", placeholder="Nombre o parte del nombre")
        user_filter = search_row[1].text_input("Usuario", placeholder="Solicitante o despachador")

    report = repo.analytics(
        date_from.isoformat(),
        date_to.isoformat(),
        station_filter,
        product_filter,
        user_filter,
    )
    if report.empty:
        with st.container(border=True):
            empty_state(
                "No hay resultados",
                "Ajusta los filtros o registra requisiciones dentro del período seleccionado.",
            )
    else:
        requested = report["SOLICITADO"].sum()
        dispatched = report["DESPACHADO"].sum()
        fulfillment = dispatched / requested * 100 if requested else 0
        report_metrics = st.columns(4)
        with report_metrics[0]:
            metric_card("Requisiciones", report["ID_REQUISICION"].nunique(), "Solicitudes únicas")
        with report_metrics[1]:
            metric_card("Productos", report["PRODUCTO"].nunique(), "Referencias distintas", "#7f56d9", "#f4f3ff")
        with report_metrics[2]:
            metric_card("Cantidad despachada", f"{dispatched:,.1f}", "Unidades consolidadas", "#067647", "#ecfdf3")
        with report_metrics[3]:
            metric_card("Nivel de cumplimiento", f"{fulfillment:.1f}%", "Solicitado vs. entregado", "#155eef", "#eff4ff")

        st.write("")
        station_tab, product_tab, status_tab, detail_tab = st.tabs(
            ["Por estación", "Por producto", "Estados", "Detalle"]
        )
        with station_tab:
            station_data = report.groupby("ESTACION", as_index=False)[["SOLICITADO", "DESPACHADO"]].sum()
            fig = px.bar(
                station_data,
                x="ESTACION",
                y=["SOLICITADO", "DESPACHADO"],
                barmode="group",
                color_discrete_map={"SOLICITADO": "#b2ccff", "DESPACHADO": "#155eef"},
                labels={"value": "Cantidad", "variable": ""},
            )
            fig.update_traces(marker_cornerradius=4)
            st.plotly_chart(chart_layout(fig, 360), use_container_width=True, config={"displayModeBar": False})
        with product_tab:
            product_data = (
                report.groupby(["PRODUCTO", "UNIDAD"], as_index=False)[["SOLICITADO", "DESPACHADO"]]
                .sum()
                .nlargest(25, "SOLICITADO")
            )
            st.dataframe(product_data, use_container_width=True, hide_index=True, height=430)
        with status_tab:
            status_data = repo.status_summary()
            fig = go.Figure(go.Pie(
                labels=status_data["ESTADO"],
                values=status_data["TOTAL"],
                hole=.68,
                marker_colors=["#155eef", "#f79009", "#12b76a", "#7f56d9", "#f04438"],
                textinfo="label+percent",
            ))
            st.plotly_chart(chart_layout(fig, 360), use_container_width=True, config={"displayModeBar": False})
        with detail_tab:
            st.dataframe(
                format_datetime_column(report),
                use_container_width=True,
                hide_index=True,
                height=430,
                column_config={"FECHA": st.column_config.DatetimeColumn("Fecha", format="DD/MM/YYYY HH:mm")},
            )
        export_columns = st.columns(2)
        export_columns[0].download_button(
            "Exportar libro de Excel",
            excel_bytes(report),
            f"reporte_requisiciones_{date_from}_{date_to}.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
        export_columns[1].download_button(
            "Exportar informe PDF",
            pdf_bytes(report, f"Reporte de requisiciones · {date_from} al {date_to}"),
            f"reporte_requisiciones_{date_from}_{date_to}.pdf",
            "application/pdf",
            use_container_width=True,
        )

elif page == "Trazabilidad":
    page_header(
        "Trazabilidad y auditoría",
        "Consulta quién hizo qué, cuándo y sobre qué registro.",
        "Control interno",
    )
    events_tab, movements_tab = st.tabs(["Eventos del sistema", "Movimientos de inventario"])
    with events_tab:
        events = repo.audit_log()
        with st.container(border=True):
            section_heading("Bitácora de eventos", "Creaciones, cambios de estado y ajustes")
            if events.empty:
                empty_state(
                    "Sin eventos auditados",
                    "Los nuevos movimientos comenzarán a registrarse automáticamente.",
                )
            else:
                st.dataframe(
                    format_datetime_column(events),
                    use_container_width=True,
                    hide_index=True,
                    height=520,
                    column_config={
                        "FECHA": st.column_config.DatetimeColumn("Fecha", format="DD/MM/YYYY HH:mm:ss"),
                        "ENTIDAD": "Entidad",
                        "REFERENCIA": "Referencia",
                        "ACCION": "Acción",
                        "USUARIO": "Usuario",
                        "DETALLE": st.column_config.TextColumn("Detalle", width="large"),
                    },
                )

elif page == "Administración":
    page_header(
        "Administración del sistema",
        "Mantén el catálogo, verifica la base de datos y protege la información.",
        "Configuración",
    )
    catalog_tab, backup_tab, health_tab = st.tabs(
        ["Catálogo de productos", "Respaldo", "Diagnóstico"]
    )
    with catalog_tab:
        products = repo.products()
        with st.container(border=True):
            section_heading("Mantenimiento del catálogo", "Crea o actualiza productos sin editar el Excel")
            mode = st.radio("Acción", ["Crear producto", "Editar producto"], horizontal=True)
            selected = None
            product_id = None
            if mode == "Editar producto":
                product_id = st.selectbox(
                    "Producto a editar",
                    products["id"].tolist(),
                    format_func=lambda value: (
                        f"{products.loc[products.id.eq(value), 'PRODUCTO'].iloc[0]} · "
                        f"{products.loc[products.id.eq(value), 'ALMACEN'].iloc[0]}"
                    ),
                )
                selected = products[products.id.eq(product_id)].iloc[0]

            form_row = st.columns(3)
            product_name = form_row[0].text_input(
                "Nombre del producto",
                value="" if selected is None else str(selected["PRODUCTO"]),
            )
            product_warehouse = form_row[1].text_input(
                "Almacén",
                value="" if selected is None else str(selected["ALMACEN"]),
            )
            product_category = form_row[2].text_input(
                "Categoría",
                value="" if selected is None else str(selected["CATEGORIA"]),
            )
            stock_row_columns = st.columns(3)
            product_unit = stock_row_columns[0].text_input(
                "Unidad",
                value="UNI" if selected is None else str(selected["UNIDAD"]),
            )
            product_stock = stock_row_columns[1].number_input(
                "Existencia",
                min_value=0.0,
                value=0.0 if selected is None else float(selected["STOCK"]),
            )
            product_minimum = stock_row_columns[2].number_input(
                "Stock mínimo",
                min_value=0.0,
                value=0.0 if selected is None else float(selected["STOCK_MINIMO"]),
            )
            action_columns = st.columns([2, 1])
            if action_columns[0].button(
                "Guardar producto",
                type="primary",
                use_container_width=True,
            ):
                try:
                    saved_id = repo.save_product(
                        product_warehouse,
                        product_category,
                        product_name,
                        product_unit,
                        product_stock,
                        product_minimum,
                        st.session_state.current_user,
                        int(product_id) if product_id is not None else None,
                    )
                    st.success(f"Producto {saved_id} guardado correctamente.")
                    st.rerun()
                except (ValueError, sqlite3.IntegrityError) as error:
                    st.error(f"No fue posible guardar: {error}")
            if mode == "Editar producto" and action_columns[1].button(
                "Desactivar",
                use_container_width=True,
            ):
                repo.deactivate_product(int(product_id), st.session_state.current_user)
                st.success("Producto desactivado.")
                st.rerun()

    with backup_tab:
        with st.container(border=True):
            section_heading("Respaldo de información", "Descarga una copia íntegra de la base de datos")
            st.info(
                "Genera un respaldo antes de importar datos, hacer ajustes masivos o mover el sistema."
            )
            backup_name = f"vyuda_system_respaldo_{date.today().isoformat()}.db"
            st.download_button(
                "Descargar respaldo ahora",
                repo.backup_bytes(),
                backup_name,
                "application/x-sqlite3",
                type="primary",
                use_container_width=True,
            )
            st.caption(
                "El archivo contiene catálogo, requisiciones, inventario, movimientos y auditoría."
            )

    with health_tab:
        health = repo.system_health()
        health_columns = st.columns(4)
        with health_columns[0]:
            metric_card("Integridad", "Correcta" if health["integrity"] == "ok" else "Revisar", "PRAGMA integrity_check")
        with health_columns[1]:
            metric_card("Productos", health["products"], "Activos en catálogo")
        with health_columns[2]:
            metric_card("Requisiciones", health["requisitions"], "Registros históricos")
        with health_columns[3]:
            metric_card("Auditoría", health["events"], "Eventos registrados")
        with st.container(border=True):
            section_heading("Información técnica", "Datos útiles para soporte y migración")
            detail_strip([
                ("Tablas", str(health["tables"])),
                ("Movimientos", str(health["movements"])),
                ("Tamaño", f"{health['size_bytes'] / 1024:.1f} KB"),
                ("Motor", "SQLite 3"),
            ])
            st.code(health["database"], language=None)
    with movements_tab:
        movements = repo.movements()
        with st.container(border=True):
            section_heading("Kardex de inventario", "Saldo anterior, movimiento y saldo resultante")
            if movements.empty:
                empty_state(
                    "Sin movimientos de inventario",
                    "Los despachos y ajustes aparecerán en este kardex.",
                )
            else:
                st.dataframe(
                    format_datetime_column(movements),
                    use_container_width=True,
                    hide_index=True,
                    height=520,
                    column_config={
                        "FECHA": st.column_config.DatetimeColumn("Fecha", format="DD/MM/YYYY HH:mm:ss"),
                        "PRODUCTO": st.column_config.TextColumn("Producto", width="large"),
                        "CANTIDAD": st.column_config.NumberColumn("Movimiento", format="%+.2f"),
                        "STOCK_ANTES": st.column_config.NumberColumn("Saldo anterior", format="%.2f"),
                        "STOCK_DESPUES": st.column_config.NumberColumn("Saldo final", format="%.2f"),
                    },
                )
