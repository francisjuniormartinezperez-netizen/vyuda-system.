from __future__ import annotations

from datetime import date, timedelta
from functools import wraps
from io import BytesIO
from pathlib import Path
import socket
from urllib.parse import quote

from flask import Flask, flash, redirect, render_template, request, send_file, session, url_for

from data_layer import InventoryRepository
from reporting import excel_bytes, pdf_bytes


ROOT = Path(__file__).resolve().parent
app = Flask(__name__)
app.secret_key = "vyuda-system-local-2026"
repo = InventoryRepository(ROOT / "data" / "vyuda_system.db")
repo.import_master_if_empty(ROOT / "MAESTRO DE PRODUCTOS.xlsx")

STATIONS = ["Parrilla", "Pasta", "Pantry", "Freidor", "Repostería", "Bar", "Caja", "Administración", "Otro"]
SHIFTS = ["Mañana", "Tarde", "Noche", "Evento"]
PRIORITIES = ["Normal", "Urgente", "Evento", "Reposición"]


def current_user() -> str:
    return session.get("display_name", "Usuario")


def current_role() -> str:
    return session.get("role", "")


def role_required(*allowed_roles):
    def decorator(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            if current_role() not in allowed_roles:
                flash("Tu perfil no tiene permiso para realizar esta acción.", "error")
                return redirect(url_for("dashboard"))
            return function(*args, **kwargs)
        return wrapped
    return decorator


def ensure_daily_backup() -> Path:
    backup = ROOT / "data" / "backups" / f"automatico_{date.today().isoformat()}.db"
    if not backup.exists():
        repo.backup_to(backup)
    return backup


ensure_daily_backup()


@app.before_request
def require_login():
    if request.endpoint in ("login", "static"):
        return None
    if "user_id" not in session:
        return redirect(url_for("login", next=request.path))
    return None


@app.context_processor
def globals_context():
    return {
        "current_user": current_user(),
        "current_role": current_role(),
        "today": date.today(),
    }


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = repo.authenticate_user(
            request.form.get("username", ""),
            request.form.get("password", ""),
        )
        if user:
            session.clear()
            session.update(
                user_id=user["id"],
                username=user["username"],
                display_name=user["display_name"],
                role=user["role"],
            )
            return redirect(request.args.get("next") or url_for("dashboard"))
        flash("Usuario o contraseña incorrectos.", "error")
    return render_template("erp/login.html")


@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/")
def dashboard():
    metrics = repo.dashboard()
    report = repo.analytics((date.today() - timedelta(days=30)).isoformat(), date.today().isoformat())
    recent = repo.recent_requisitions(7).to_dict("records")
    critical = repo.critical_products(7).to_dict("records")
    stations = []
    top_products = []
    if not report.empty:
        station_df = report.groupby("ESTACION", as_index=False)["DESPACHADO"].sum().sort_values("DESPACHADO", ascending=False)
        maximum = max(float(station_df["DESPACHADO"].max()), 1)
        stations = [
            {**row, "PERCENT": round(float(row["DESPACHADO"]) / maximum * 100, 1)}
            for row in station_df.to_dict("records")
        ]
        top_products = (
            report.groupby(["PRODUCTO", "UNIDAD"], as_index=False)["SOLICITADO"]
            .sum().nlargest(6, "SOLICITADO").to_dict("records")
        )
    return render_template(
        "erp/dashboard.html",
        active="dashboard",
        metrics=metrics,
        recent=recent,
        critical=critical,
        stations=stations,
        top_products=top_products,
    )


@app.route("/requisitions/new", methods=["GET", "POST"])
@role_required("Administrador", "Solicitante", "Almacén")
def new_requisition():
    if request.method == "POST":
        requester = request.form.get("requester", "").strip()
        product_ids = request.form.getlist("product_id")
        quantities = request.form.getlist("quantity")
        items = [
            {"id": int(product_id), "quantity": float(quantity)}
            for product_id, quantity in zip(product_ids, quantities)
            if product_id and float(quantity or 0) > 0
        ]
        if not requester or not items:
            flash("Indica el solicitante y agrega al menos un producto.", "error")
        else:
            req_id = repo.create_requisition(
                {
                    "requester": requester,
                    "station": request.form["station"],
                    "shift": request.form["shift"],
                    "priority": request.form["priority"],
                    "comment": request.form.get("comment", ""),
                },
                items,
            )
            flash(f"Requisición {req_id} enviada a almacén.", "success")
            return redirect(url_for("dispatch_center", id=req_id))
    products_df = repo.products_with_stations()
    products_df["NIVEL"] = products_df.apply(
        lambda row: "Sin stock"
        if row.STOCK <= 0
        else ("Stock bajo" if row.STOCK <= row.STOCK_MINIMO else "Disponible"),
        axis=1,
    )
    warehouse_summary = (
        products_df.groupby("ALMACEN", as_index=False)
        .agg(
            PRODUCTOS=("id", "count"),
            DISPONIBLES=("NIVEL", lambda values: int((values == "Disponible").sum())),
            ALERTAS=("NIVEL", lambda values: int((values != "Disponible").sum())),
        )
        .sort_values("ALMACEN")
        .to_dict("records")
    )
    return render_template(
        "erp/new_requisition.html",
        active="new",
        products=products_df.to_dict("records"),
        warehouses=warehouse_summary,
        stations=STATIONS,
        shifts=SHIFTS,
        priorities=PRIORITIES,
    )


@app.get("/dispatch")
@role_required("Administrador", "Almacén")
def dispatch_center():
    queue = repo.requisition_queue()
    selected_id = request.args.get("id") or (queue.iloc[0]["ID"] if not queue.empty else None)
    requisition = detail = None
    if selected_id:
        requisition, detail_df = repo.requisition_detail(selected_id)
        detail = detail_df.to_dict("records")
    return render_template(
        "erp/dispatch.html",
        active="dispatch",
        queue=queue.to_dict("records"),
        requisition=requisition,
        detail=detail,
    )


@app.post("/dispatch/<req_id>/start")
@role_required("Administrador", "Almacén")
def start_dispatch(req_id):
    repo.start_requisition(req_id, request.form.get("operator", current_user()))
    flash("Preparación iniciada.", "success")
    return redirect(url_for("dispatch_center", id=req_id))


@app.post("/dispatch/<req_id>/confirm")
@role_required("Administrador", "Almacén")
def confirm_dispatch(req_id):
    _, detail = repo.requisition_detail(req_id)
    quantities = {
        int(row["id"]): float(request.form.get(f"qty_{int(row['id'])}", 0) or 0)
        for _, row in detail.iterrows()
    }
    try:
        status = repo.dispatch(
            req_id,
            quantities,
            request.form.get("operator", current_user()),
            request.form.get("note", ""),
        )
        flash(f"Despacho registrado como {status}.", "success")
    except ValueError as error:
        flash(str(error), "error")
    return redirect(url_for("dispatch_center"))


@app.post("/dispatch/<req_id>/reject")
@role_required("Administrador", "Almacén")
def reject_requisition(req_id):
    try:
        repo.reject_requisition(
            req_id,
            current_user(),
            request.form.get("reason", ""),
        )
        flash("Requisición rechazada y registrada en auditoría.", "success")
    except ValueError as error:
        flash(str(error), "error")
    return redirect(url_for("dispatch_center"))


@app.get("/requisitions/<req_id>/whatsapp")
def share_requisition_whatsapp(req_id):
    requisition, detail = repo.requisition_detail(req_id)
    lines = [
        "VYUDA SYSTEM",
        f"Requisición: {req_id}",
        f"Estación: {requisition['station']}",
        f"Solicitante: {requisition['requester']}",
        f"Turno: {requisition['shift']}",
        f"Prioridad: {requisition['priority']}",
        f"Estado: {requisition['status']}",
        "",
        "PRODUCTOS:",
    ]
    for _, item in detail.iterrows():
        requested = float(item["SOLICITADO"])
        dispatched = float(item["DESPACHADO"])
        quantity = f"{requested:g} {item['UNIDAD']}"
        if dispatched:
            quantity += f" · despachado {dispatched:g}"
        lines.append(f"• {item['PRODUCTO']}: {quantity}")
    if requisition["comment"]:
        lines.extend(["", f"Nota: {requisition['comment']}"])
    lines.extend(["", "Generado desde Vyuda System"])
    return redirect(f"https://wa.me/?text={quote(chr(10).join(lines))}")


@app.get("/inventory")
@role_required("Administrador", "Almacén", "Gerencia")
def inventory():
    products = repo.products()
    products["NIVEL"] = products.apply(
        lambda row: "Agotado" if row.STOCK <= 0 else ("Crítico" if row.STOCK <= row.STOCK_MINIMO else "Disponible"),
        axis=1,
    )
    warehouse = request.args.get("warehouse", "Todos")
    level = request.args.get("level", "Todos")
    search = request.args.get("search", "").strip()
    view = products.copy()
    if warehouse != "Todos":
        view = view[view["ALMACEN"].eq(warehouse)]
    if level != "Todos":
        view = view[view["NIVEL"].eq(level)]
    if search:
        view = view[
            view["PRODUCTO"].str.contains(search, case=False, na=False)
            | view["CATEGORIA"].str.contains(search, case=False, na=False)
        ]
    return render_template(
        "erp/inventory.html",
        active="inventory",
        products=view.to_dict("records"),
        all_products=products.to_dict("records"),
        warehouses=sorted(products["ALMACEN"].unique().tolist()),
        warehouse=warehouse,
        level=level,
        search=search,
        totals={
            "active": len(products),
            "critical": int(products["NIVEL"].isin(["Crítico", "Agotado"]).sum()),
            "empty": int(products["NIVEL"].eq("Agotado").sum()),
            "warehouses": products["ALMACEN"].nunique(),
        },
    )


@app.post("/inventory/adjust")
@role_required("Administrador", "Almacén")
def adjust_inventory():
    try:
        repo.adjust_stock(
            int(request.form["product_id"]),
            float(request.form["stock"]),
            request.form.get("user", current_user()),
            request.form["reason"],
        )
        flash("Ajuste registrado en el kardex.", "success")
    except ValueError as error:
        flash(str(error), "error")
    return redirect(url_for("inventory"))


def report_data():
    date_from = request.args.get("from", (date.today() - timedelta(days=30)).isoformat())
    date_to = request.args.get("to", date.today().isoformat())
    station = request.args.get("station", "Todas")
    product = request.args.get("product", "")
    user = request.args.get("user", "")
    return date_from, date_to, station, product, user, repo.analytics(date_from, date_to, station, product, user)


@app.get("/reports")
@role_required("Administrador", "Gerencia", "Almacén")
def reports():
    date_from, date_to, station, product, user, data = report_data()
    station_rows = product_rows = []
    if not data.empty:
        station_rows = data.groupby("ESTACION", as_index=False)[["SOLICITADO", "DESPACHADO"]].sum().to_dict("records")
        product_rows = (
            data.groupby(["PRODUCTO", "UNIDAD"], as_index=False)[["SOLICITADO", "DESPACHADO"]]
            .sum().nlargest(20, "SOLICITADO").to_dict("records")
        )
    requested = float(data["SOLICITADO"].sum()) if not data.empty else 0
    dispatched = float(data["DESPACHADO"].sum()) if not data.empty else 0
    return render_template(
        "erp/reports.html",
        active="reports",
        rows=data.to_dict("records"),
        station_rows=station_rows,
        product_rows=product_rows,
        stations=STATIONS,
        filters={"from": date_from, "to": date_to, "station": station, "product": product, "user": user},
        totals={
            "requisitions": data["ID_REQUISICION"].nunique() if not data.empty else 0,
            "products": data["PRODUCTO"].nunique() if not data.empty else 0,
            "dispatched": dispatched,
            "fulfillment": dispatched / requested * 100 if requested else 0,
        },
    )


@app.get("/reports/excel")
@role_required("Administrador", "Gerencia", "Almacén")
def export_excel():
    date_from, date_to, _, _, _, data = report_data()
    return send_file(
        BytesIO(excel_bytes(data)),
        as_attachment=True,
        download_name=f"reporte_{date_from}_{date_to}.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.get("/reports/pdf")
@role_required("Administrador", "Gerencia", "Almacén")
def export_pdf():
    date_from, date_to, _, _, _, data = report_data()
    return send_file(
        BytesIO(pdf_bytes(data, f"Reporte de requisiciones · {date_from} al {date_to}")),
        as_attachment=True,
        download_name=f"reporte_{date_from}_{date_to}.pdf",
        mimetype="application/pdf",
    )


@app.get("/audit")
@role_required("Administrador", "Gerencia")
def audit():
    return render_template(
        "erp/audit.html",
        active="audit",
        events=repo.audit_log().to_dict("records"),
        movements=repo.movements().to_dict("records"),
    )


@app.route("/admin", methods=["GET", "POST"])
@role_required("Administrador")
def admin():
    if request.method == "POST":
        try:
            product_id = request.form.get("product_id")
            repo.save_product(
                request.form["warehouse"],
                request.form.get("category", ""),
                request.form["name"],
                request.form["unit"],
                float(request.form.get("stock", 0)),
                float(request.form.get("minimum_stock", 0)),
                current_user(),
                int(product_id) if product_id else None,
            )
            flash("Producto guardado correctamente.", "success")
        except Exception as error:
            flash(f"No fue posible guardar el producto: {error}", "error")
        return redirect(url_for("admin"))
    return render_template(
        "erp/admin.html",
        active="admin",
        health=repo.system_health(),
        products=repo.products().to_dict("records"),
        stations=STATIONS,
        selected_station=request.args.get("station", "Parrilla"),
        assigned_ids=repo.station_assignments(request.args.get("station", "Parrilla")),
        users=repo.users().to_dict("records"),
    )


@app.post("/admin/stations")
@role_required("Administrador")
def update_station_catalog():
    station = request.form["station"]
    product_ids = [int(value) for value in request.form.getlist("product_ids")]
    repo.replace_station_assignments(station, product_ids, current_user())
    flash(f"Catálogo de {station} actualizado con {len(product_ids)} productos.", "success")
    return redirect(url_for("admin", station=station))


@app.post("/admin/users")
@role_required("Administrador")
def create_user():
    try:
        repo.save_user(
            request.form["username"],
            request.form["display_name"],
            request.form["password"],
            request.form["role"],
            current_user(),
        )
        flash("Usuario creado correctamente.", "success")
    except Exception as error:
        flash(f"No fue posible crear el usuario: {error}", "error")
    return redirect(url_for("admin"))


@app.post("/admin/users/<int:user_id>/password")
@role_required("Administrador")
def change_user_password(user_id):
    try:
        repo.change_password(user_id, request.form["password"], current_user())
        flash("Contraseña actualizada.", "success")
    except ValueError as error:
        flash(str(error), "error")
    return redirect(url_for("admin"))


@app.get("/admin/backup")
@role_required("Administrador")
def backup():
    return send_file(
        BytesIO(repo.backup_bytes()),
        as_attachment=True,
        download_name=f"vyuda_system_respaldo_{date.today().isoformat()}.db",
        mimetype="application/x-sqlite3",
    )


if __name__ == "__main__":
    hostname = socket.gethostname()
    try:
        local_ip = socket.gethostbyname(hostname)
    except OSError:
        local_ip = "127.0.0.1"
    print("Vyuda System disponible en:")
    print("  Este equipo: http://127.0.0.1:5000")
    print(f"  Red local:   http://{local_ip}:5000")
    app.run(host="0.0.0.0", port=5000, debug=False)
