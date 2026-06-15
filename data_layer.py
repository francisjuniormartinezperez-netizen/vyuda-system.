from __future__ import annotations

import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pandas as pd
from werkzeug.security import check_password_hash, generate_password_hash


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    warehouse TEXT NOT NULL,
    area TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT 'UNI',
    stock REAL NOT NULL DEFAULT 0,
    minimum_stock REAL NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    UNIQUE(warehouse, name, unit)
);

CREATE TABLE IF NOT EXISTS requisitions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    requester TEXT NOT NULL,
    station TEXT NOT NULL,
    shift TEXT NOT NULL,
    priority TEXT NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Pendiente',
    updated_at TEXT NOT NULL,
    processed_by TEXT NOT NULL DEFAULT '',
    dispatch_note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS requisition_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    requisition_id TEXT NOT NULL REFERENCES requisitions(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    requested_qty REAL NOT NULL,
    dispatched_qty REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'Pendiente'
);

CREATE TABLE IF NOT EXISTS inventory_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    product_id INTEGER NOT NULL REFERENCES products(id),
    movement_type TEXT NOT NULL,
    quantity REAL NOT NULL,
    stock_before REAL NOT NULL,
    stock_after REAL NOT NULL,
    reference TEXT NOT NULL DEFAULT '',
    user_name TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    action TEXT NOT NULL,
    user_name TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS product_stations (
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    station TEXT NOT NULL,
    PRIMARY KEY(product_id, station)
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_req_status ON requisitions(status);
CREATE INDEX IF NOT EXISTS ix_req_created ON requisitions(created_at);
CREATE INDEX IF NOT EXISTS ix_items_req ON requisition_items(requisition_id);
CREATE INDEX IF NOT EXISTS ix_movements_product ON inventory_movements(product_id);
CREATE INDEX IF NOT EXISTS ix_audit_entity ON audit_events(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS ix_product_stations_station ON product_stations(station);
CREATE INDEX IF NOT EXISTS ix_users_username ON users(username);
"""


class InventoryRepository:
    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.executescript(SCHEMA)
        self.seed_product_stations_if_empty()
        self.seed_users_if_empty()

    def seed_users_if_empty(self) -> int:
        defaults = [
            ("admin", "Administrador Vyuda", "Administrador"),
            ("almacen", "Encargado de almacén", "Almacén"),
            ("solicitante", "Empleado solicitante", "Solicitante"),
            ("gerencia", "Gerencia Vyuda", "Gerencia"),
        ]
        with self.connection() as conn:
            if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                return 0
            now = datetime.now().isoformat(timespec="seconds")
            conn.executemany(
                """INSERT INTO users
                   (username, display_name, password_hash, role, active, created_at)
                   VALUES (?, ?, ?, ?, 1, ?)""",
                [
                    (username, display_name, generate_password_hash("Vyuda2026!"), role, now)
                    for username, display_name, role in defaults
                ],
            )
        return len(defaults)

    def authenticate_user(self, username: str, password: str) -> dict | None:
        with self.connection() as conn:
            user = conn.execute(
                """SELECT id, username, display_name, password_hash, role
                   FROM users WHERE username = ? AND active = 1""",
                (username.strip().lower(),),
            ).fetchone()
        if not user or not check_password_hash(user["password_hash"], password):
            return None
        result = dict(user)
        result.pop("password_hash", None)
        return result

    def users(self) -> pd.DataFrame:
        return self._frame(
            """SELECT id, username AS USUARIO, display_name AS NOMBRE,
                      role AS ROL, active AS ACTIVO, created_at AS CREADO
               FROM users ORDER BY role, display_name"""
        )

    def save_user(
        self,
        username: str,
        display_name: str,
        password: str,
        role: str,
        actor: str,
    ) -> int:
        username = username.strip().lower()
        if not username or not display_name.strip() or not password:
            raise ValueError("Usuario, nombre y contraseña son obligatorios.")
        if role not in ("Administrador", "Almacén", "Solicitante", "Gerencia"):
            raise ValueError("Rol no válido.")
        with self.connection() as conn:
            cursor = conn.execute(
                """INSERT INTO users
                   (username, display_name, password_hash, role, active, created_at)
                   VALUES (?, ?, ?, ?, 1, ?)""",
                (
                    username,
                    display_name.strip(),
                    generate_password_hash(password),
                    role,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
            self._audit(
                conn,
                "Usuario",
                username,
                "Usuario creado",
                actor,
                f"{display_name.strip()} · rol {role}",
            )
            return int(cursor.lastrowid)

    def change_password(self, user_id: int, new_password: str, actor: str) -> None:
        if len(new_password) < 8:
            raise ValueError("La contraseña debe tener al menos 8 caracteres.")
        with self.connection() as conn:
            user = conn.execute(
                "SELECT username FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if not user:
                raise ValueError("Usuario no encontrado.")
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_password), user_id),
            )
            self._audit(
                conn, "Usuario", user["username"], "Contraseña actualizada", actor, ""
            )

    def seed_product_stations_if_empty(self) -> int:
        rules = {
            "Bar": {"warehouses": {"BAR"}, "categories": set()},
            "Parrilla": {"warehouses": set(), "categories": {"CARNE", "PESCADO", "MARISCOS"}},
            "Freidor": {"warehouses": set(), "categories": {"FREIDOR"}},
            "Pasta": {"warehouses": set(), "categories": {"PREPARADO", "LACTEOS", "VEGETAL", "PANES"}},
            "Pantry": {"warehouses": set(), "categories": {"VEGETAL", "FRUTAS", "LACTEOS", "EMBUTIDOS", "OTROS"}},
            "Repostería": {"warehouses": set(), "categories": {"LACTEOS", "FRUTAS", "PANES", "PREPARADO"}},
        }
        with self.connection() as conn:
            if conn.execute("SELECT COUNT(*) FROM product_stations").fetchone()[0]:
                return 0
            products = conn.execute(
                "SELECT id, warehouse, category FROM products WHERE active = 1"
            ).fetchall()
            assignments = []
            for product in products:
                warehouse = str(product["warehouse"]).strip().upper()
                category = str(product["category"]).strip().upper()
                matched = False
                for station, rule in rules.items():
                    if warehouse in rule["warehouses"] or category in rule["categories"]:
                        assignments.append((product["id"], station))
                        matched = True
                if not matched:
                    assignments.extend((product["id"], station) for station in ("Caja", "Administración", "Otro"))
            conn.executemany(
                "INSERT OR IGNORE INTO product_stations(product_id, station) VALUES (?, ?)",
                assignments,
            )
        return len(assignments)

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.database_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def import_master_if_empty(self, excel_path: str | Path) -> int:
        with self.connection() as conn:
            if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]:
                return 0

        workbook = pd.ExcelFile(excel_path)
        rows: list[tuple] = []
        for sheet in workbook.sheet_names:
            data = pd.read_excel(excel_path, sheet_name=sheet)
            data.columns = [str(col).strip().upper() for col in data.columns]
            for col in ("AREA", "CATEGORIA", "PRODUCTO", "UNIDAD", "STOCK INICIAL", "STOCK MINIMO", "ACTIVO"):
                if col not in data:
                    data[col] = ""
            for _, row in data.iterrows():
                product = str(row["PRODUCTO"] or "").strip()
                if not product or product.lower() == "nan":
                    continue
                active = str(row["ACTIVO"] or "").strip().upper()
                if active not in ("", "SI", "NAN"):
                    continue
                rows.append((
                    sheet.strip(),
                    self._text(row["AREA"]),
                    self._text(row["CATEGORIA"]),
                    product,
                    self._text(row["UNIDAD"]) or "UNI",
                    self._number(row["STOCK INICIAL"]),
                    self._number(row["STOCK MINIMO"]),
                ))

        with self.connection() as conn:
            conn.executemany(
                """INSERT OR IGNORE INTO products
                   (warehouse, area, category, name, unit, stock, minimum_stock)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )
        self.seed_product_stations_if_empty()
        return len(rows)

    def products(self, search: str = "", warehouse: str = "Todos", category: str = "Todas") -> pd.DataFrame:
        query = """SELECT id, warehouse AS ALMACEN, area AS AREA, category AS CATEGORIA,
                          name AS PRODUCTO, unit AS UNIDAD, stock AS STOCK,
                          minimum_stock AS STOCK_MINIMO
                   FROM products WHERE active = 1"""
        params: list[object] = []
        if warehouse != "Todos":
            query += " AND warehouse = ?"
            params.append(warehouse)
        if category != "Todas":
            query += " AND category = ?"
            params.append(category)
        if search.strip():
            query += " AND (name LIKE ? OR category LIKE ? OR warehouse LIKE ?)"
            token = f"%{search.strip()}%"
            params.extend([token, token, token])
        query += " ORDER BY warehouse, category, name"
        return self._frame(query, params)

    def products_with_stations(self) -> pd.DataFrame:
        return self._frame(
            """SELECT p.id, p.warehouse AS ALMACEN, p.area AS AREA, p.category AS CATEGORIA,
                      p.name AS PRODUCTO, p.unit AS UNIDAD, p.stock AS STOCK,
                      p.minimum_stock AS STOCK_MINIMO,
                      COALESCE(GROUP_CONCAT(ps.station, '|'), '') AS ESTACIONES
               FROM products p
               LEFT JOIN product_stations ps ON ps.product_id = p.id
               WHERE p.active = 1
               GROUP BY p.id
               ORDER BY p.warehouse, p.category, p.name"""
        )

    def station_assignments(self, station: str) -> set[int]:
        frame = self._frame(
            "SELECT product_id FROM product_stations WHERE station = ?",
            [station],
        )
        return set(frame["product_id"].astype(int).tolist()) if not frame.empty else set()

    def replace_station_assignments(self, station: str, product_ids: list[int], user_name: str) -> None:
        with self.connection() as conn:
            conn.execute("DELETE FROM product_stations WHERE station = ?", (station,))
            conn.executemany(
                "INSERT INTO product_stations(product_id, station) VALUES (?, ?)",
                [(int(product_id), station) for product_id in product_ids],
            )
            self._audit(
                conn,
                "Estación",
                station,
                "Catálogo actualizado",
                user_name.strip(),
                f"{len(product_ids)} productos asignados",
            )

    def save_product(
        self,
        warehouse: str,
        category: str,
        name: str,
        unit: str,
        stock: float,
        minimum_stock: float,
        user_name: str,
        product_id: int | None = None,
        area: str = "",
    ) -> int:
        if not warehouse.strip() or not name.strip() or not unit.strip():
            raise ValueError("Almacén, producto y unidad son obligatorios.")
        now = datetime.now().isoformat(timespec="seconds")
        with self.connection() as conn:
            if product_id is None:
                cursor = conn.execute(
                    """INSERT INTO products
                       (warehouse, area, category, name, unit, stock, minimum_stock, active)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 1)""",
                    (
                        warehouse.strip(), area.strip(), category.strip(), name.strip().upper(),
                        unit.strip().upper(), max(0, float(stock)), max(0, float(minimum_stock)),
                    ),
                )
                product_id = int(cursor.lastrowid)
                self._audit(
                    conn, "Producto", str(product_id), "Producto creado", user_name.strip(),
                    f"{name.strip().upper()} · {warehouse.strip()}", now,
                )
            else:
                current = conn.execute(
                    "SELECT name, stock FROM products WHERE id = ?",
                    (product_id,),
                ).fetchone()
                if not current:
                    raise ValueError("El producto seleccionado ya no existe.")
                conn.execute(
                    """UPDATE products
                       SET warehouse = ?, area = ?, category = ?, name = ?, unit = ?,
                           stock = ?, minimum_stock = ?, active = 1
                       WHERE id = ?""",
                    (
                        warehouse.strip(), area.strip(), category.strip(), name.strip().upper(),
                        unit.strip().upper(), max(0, float(stock)), max(0, float(minimum_stock)),
                        product_id,
                    ),
                )
                self._audit(
                    conn, "Producto", str(product_id), "Producto actualizado", user_name.strip(),
                    f"{current['name']} → {name.strip().upper()}", now,
                )
                stock_before = float(current["stock"])
                stock_after = max(0, float(stock))
                if stock_before != stock_after:
                    conn.execute(
                        """INSERT INTO inventory_movements
                           (created_at, product_id, movement_type, quantity, stock_before, stock_after,
                            reference, user_name, note)
                           VALUES (?, ?, 'Ajuste', ?, ?, ?, 'EDICION-CATALOGO', ?, ?)""",
                        (
                            now, product_id, stock_after - stock_before, stock_before, stock_after,
                            user_name.strip(), "Actualización desde Administración",
                        ),
                    )
        return product_id

    def deactivate_product(self, product_id: int, user_name: str) -> None:
        with self.connection() as conn:
            product = conn.execute("SELECT name FROM products WHERE id = ?", (product_id,)).fetchone()
            if not product:
                raise ValueError("Producto no encontrado.")
            conn.execute("UPDATE products SET active = 0 WHERE id = ?", (product_id,))
            self._audit(
                conn, "Producto", str(product_id), "Producto desactivado", user_name.strip(),
                product["name"],
            )

    def create_requisition(self, header: dict, items: list[dict]) -> str:
        now = datetime.now().isoformat(timespec="seconds")
        req_id = f"REQ-{datetime.now():%Y%m%d}-{uuid4().hex[:6].upper()}"
        with self.connection() as conn:
            conn.execute(
                """INSERT INTO requisitions
                   (id, created_at, requester, station, shift, priority, comment, status, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'Pendiente', ?)""",
                (
                    req_id, now, header["requester"].strip(), header["station"],
                    header["shift"], header["priority"], header.get("comment", "").strip(), now,
                ),
            )
            conn.executemany(
                """INSERT INTO requisition_items
                   (requisition_id, product_id, requested_qty)
                   VALUES (?, ?, ?)""",
                [(req_id, int(item["id"]), float(item["quantity"])) for item in items],
            )
            self._audit(
                conn,
                "Requisición",
                req_id,
                "Creada",
                header["requester"].strip(),
                f"{len(items)} productos · {header['station']} · prioridad {header['priority']}",
                now,
            )
        return req_id

    def requisition_queue(self) -> pd.DataFrame:
        return self._frame(
            """SELECT r.id AS ID, r.created_at AS FECHA, r.requester AS SOLICITANTE,
                      r.station AS ESTACION, r.priority AS PRIORIDAD, r.status AS ESTADO,
                      COUNT(i.id) AS PRODUCTOS, SUM(i.requested_qty) AS CANTIDAD
               FROM requisitions r JOIN requisition_items i ON i.requisition_id = r.id
               WHERE r.status IN ('Pendiente', 'En proceso', 'Parcial')
               GROUP BY r.id ORDER BY
                 CASE r.priority WHEN 'Urgente' THEN 0 WHEN 'Evento' THEN 1 ELSE 2 END,
                 r.created_at"""
        )

    def requisition_detail(self, req_id: str) -> tuple[dict, pd.DataFrame]:
        with self.connection() as conn:
            header = conn.execute("SELECT * FROM requisitions WHERE id = ?", (req_id,)).fetchone()
        if not header:
            raise ValueError("La requisicion no existe.")
        detail = self._frame(
            """SELECT i.id, p.id AS product_id, p.name AS PRODUCTO, p.unit AS UNIDAD,
                      p.warehouse AS ALMACEN, p.stock AS STOCK, i.requested_qty AS SOLICITADO,
                      i.dispatched_qty AS DESPACHADO, i.status AS ESTADO
               FROM requisition_items i JOIN products p ON p.id = i.product_id
               WHERE i.requisition_id = ? ORDER BY p.name""",
            [req_id],
        )
        return dict(header), detail

    def start_requisition(self, req_id: str, user_name: str) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self.connection() as conn:
            result = conn.execute(
                """UPDATE requisitions SET status = 'En proceso', processed_by = ?, updated_at = ?
                   WHERE id = ? AND status = 'Pendiente'""",
                (user_name.strip(), now, req_id),
            )
            if result.rowcount:
                self._audit(conn, "Requisición", req_id, "En proceso", user_name.strip(), "Preparación iniciada", now)

    def dispatch(self, req_id: str, quantities: dict[int, float], user_name: str, note: str = "") -> str:
        now = datetime.now().isoformat(timespec="seconds")
        with self.connection() as conn:
            items = conn.execute(
                """SELECT i.id, i.product_id, i.requested_qty, i.dispatched_qty, p.stock, p.name
                   FROM requisition_items i JOIN products p ON p.id = i.product_id
                   WHERE i.requisition_id = ?""",
                (req_id,),
            ).fetchall()
            if not items:
                raise ValueError("La requisicion no contiene productos.")

            total_requested = total_dispatched = 0.0
            for item in items:
                requested = float(item["requested_qty"])
                previous = float(item["dispatched_qty"])
                dispatched = max(0.0, min(float(quantities.get(item["id"], previous)), requested))
                delta = dispatched - previous
                stock_before = float(item["stock"])
                if delta > stock_before:
                    raise ValueError(f"Stock insuficiente para {item['name']}. Disponible: {stock_before:g}.")
                stock_after = stock_before - delta
                item_status = "Rechazada" if dispatched <= 0 else ("Parcial" if dispatched < requested else "Completada")
                conn.execute(
                    "UPDATE requisition_items SET dispatched_qty = ?, status = ? WHERE id = ?",
                    (dispatched, item_status, item["id"]),
                )
                if delta:
                    conn.execute("UPDATE products SET stock = ? WHERE id = ?", (stock_after, item["product_id"]))
                    conn.execute(
                        """INSERT INTO inventory_movements
                           (created_at, product_id, movement_type, quantity, stock_before, stock_after,
                            reference, user_name, note)
                           VALUES (?, ?, 'Despacho', ?, ?, ?, ?, ?, ?)""",
                        (now, item["product_id"], -delta, stock_before, stock_after, req_id, user_name.strip(), note.strip()),
                    )
                total_requested += requested
                total_dispatched += dispatched

            if total_dispatched <= 0:
                status = "Rechazada"
            elif total_dispatched < total_requested:
                status = "Parcial"
            else:
                status = "Completada"
            conn.execute(
                """UPDATE requisitions SET status = ?, processed_by = ?, dispatch_note = ?, updated_at = ?
                   WHERE id = ?""",
                (status, user_name.strip(), note.strip(), now, req_id),
            )
            self._audit(
                conn,
                "Requisición",
                req_id,
                f"Despacho {status.lower()}",
                user_name.strip(),
                note.strip() or f"Despachado {total_dispatched:g} de {total_requested:g}",
                now,
            )
        return status

    def reject_requisition(self, req_id: str, user_name: str, reason: str) -> None:
        if not reason.strip():
            raise ValueError("Debes indicar el motivo del rechazo.")
        now = datetime.now().isoformat(timespec="seconds")
        with self.connection() as conn:
            requisition = conn.execute(
                "SELECT status FROM requisitions WHERE id = ?",
                (req_id,),
            ).fetchone()
            if not requisition:
                raise ValueError("Requisición no encontrada.")
            if requisition["status"] not in ("Pendiente", "En proceso"):
                raise ValueError("Solo pueden rechazarse requisiciones pendientes o en proceso.")
            dispatched = conn.execute(
                "SELECT COALESCE(SUM(dispatched_qty), 0) FROM requisition_items WHERE requisition_id = ?",
                (req_id,),
            ).fetchone()[0]
            if float(dispatched) > 0:
                raise ValueError("No puede rechazarse porque ya tiene productos despachados.")
            conn.execute(
                """UPDATE requisitions
                   SET status = 'Rechazada', processed_by = ?, dispatch_note = ?, updated_at = ?
                   WHERE id = ?""",
                (user_name.strip(), reason.strip(), now, req_id),
            )
            conn.execute(
                "UPDATE requisition_items SET status = 'Rechazada' WHERE requisition_id = ?",
                (req_id,),
            )
            self._audit(
                conn, "Requisición", req_id, "Rechazada", user_name.strip(), reason.strip(), now
            )

    def adjust_stock(self, product_id: int, new_stock: float, user_name: str, note: str) -> None:
        with self.connection() as conn:
            product = conn.execute("SELECT stock FROM products WHERE id = ?", (product_id,)).fetchone()
            if not product:
                raise ValueError("Producto no encontrado.")
            before = float(product["stock"])
            after = max(0.0, float(new_stock))
            conn.execute("UPDATE products SET stock = ? WHERE id = ?", (after, product_id))
            conn.execute(
                """INSERT INTO inventory_movements
                   (created_at, product_id, movement_type, quantity, stock_before, stock_after,
                    reference, user_name, note)
                   VALUES (?, ?, 'Ajuste', ?, ?, ?, 'AJUSTE-MANUAL', ?, ?)""",
                (datetime.now().isoformat(timespec="seconds"), product_id, after - before, before, after, user_name, note),
            )
            self._audit(
                conn,
                "Producto",
                str(product_id),
                "Ajuste de inventario",
                user_name.strip(),
                f"Stock {before:g} → {after:g}. {note.strip()}",
            )

    def dashboard(self) -> dict:
        today = datetime.now().date().isoformat()
        with self.connection() as conn:
            scalar = lambda sql, args=(): conn.execute(sql, args).fetchone()[0] or 0
            requested = float(scalar(
                """SELECT SUM(i.requested_qty) FROM requisition_items i
                   JOIN requisitions r ON r.id = i.requisition_id
                   WHERE date(r.created_at) = ?""",
                (today,),
            ))
            dispatched = float(scalar(
                """SELECT SUM(i.dispatched_qty) FROM requisition_items i
                   JOIN requisitions r ON r.id = i.requisition_id
                   WHERE date(r.created_at) = ?""",
                (today,),
            ))
            return {
                "today": scalar("SELECT COUNT(*) FROM requisitions WHERE date(created_at) = ?", (today,)),
                "pending": scalar("SELECT COUNT(*) FROM requisitions WHERE status IN ('Pendiente','En proceso','Parcial')"),
                "completed": scalar("SELECT COUNT(*) FROM requisitions WHERE status = 'Completada' AND date(updated_at) = ?", (today,)),
                "critical": scalar("SELECT COUNT(*) FROM products WHERE active = 1 AND stock <= minimum_stock"),
                "fulfillment": round((dispatched / requested * 100), 1) if requested else 0,
            }

    def recent_requisitions(self, limit: int = 6) -> pd.DataFrame:
        return self._frame(
            """SELECT r.id AS ID, r.created_at AS FECHA, r.requester AS SOLICITANTE,
                      r.station AS ESTACION, r.priority AS PRIORIDAD, r.status AS ESTADO,
                      COUNT(i.id) AS PRODUCTOS
               FROM requisitions r JOIN requisition_items i ON i.requisition_id = r.id
               GROUP BY r.id ORDER BY r.created_at DESC LIMIT ?""",
            [limit],
        )

    def critical_products(self, limit: int = 8) -> pd.DataFrame:
        return self._frame(
            """SELECT id, warehouse AS ALMACEN, category AS CATEGORIA, name AS PRODUCTO,
                      unit AS UNIDAD, stock AS STOCK, minimum_stock AS STOCK_MINIMO
               FROM products
               WHERE active = 1 AND stock <= minimum_stock
               ORDER BY CASE WHEN stock <= 0 THEN 0 ELSE 1 END,
                        (stock - minimum_stock), name
               LIMIT ?""",
            [limit],
        )

    def status_summary(self) -> pd.DataFrame:
        return self._frame(
            """SELECT status AS ESTADO, COUNT(*) AS TOTAL
               FROM requisitions GROUP BY status ORDER BY TOTAL DESC"""
        )

    def analytics(self, date_from: str, date_to: str, station: str = "Todas", product: str = "", user: str = "") -> pd.DataFrame:
        query = """SELECT r.id AS ID_REQUISICION, r.created_at AS FECHA, r.requester AS SOLICITANTE,
                          r.station AS ESTACION, r.shift AS TURNO, r.priority AS PRIORIDAD,
                          r.status AS ESTADO, p.warehouse AS ALMACEN, p.category AS CATEGORIA,
                          p.name AS PRODUCTO, p.unit AS UNIDAD, i.requested_qty AS SOLICITADO,
                          i.dispatched_qty AS DESPACHADO, r.processed_by AS DESPACHADO_POR,
                          r.dispatch_note AS NOTA
                   FROM requisitions r
                   JOIN requisition_items i ON i.requisition_id = r.id
                   JOIN products p ON p.id = i.product_id
                   WHERE date(r.created_at) BETWEEN ? AND ?"""
        params: list[object] = [date_from, date_to]
        if station != "Todas":
            query += " AND r.station = ?"
            params.append(station)
        if product.strip():
            query += " AND p.name LIKE ?"
            params.append(f"%{product.strip()}%")
        if user.strip():
            query += " AND (r.requester LIKE ? OR r.processed_by LIKE ?)"
            params.extend([f"%{user.strip()}%", f"%{user.strip()}%"])
        query += " ORDER BY r.created_at DESC, r.id, p.name"
        return self._frame(query, params)

    def movements(self, limit: int = 500) -> pd.DataFrame:
        return self._frame(
            """SELECT m.created_at AS FECHA, p.name AS PRODUCTO, p.unit AS UNIDAD,
                      m.movement_type AS TIPO, m.quantity AS CANTIDAD,
                      m.stock_before AS STOCK_ANTES, m.stock_after AS STOCK_DESPUES,
                      m.reference AS REFERENCIA, m.user_name AS USUARIO, m.note AS NOTA
               FROM inventory_movements m JOIN products p ON p.id = m.product_id
               ORDER BY m.created_at DESC LIMIT ?""",
            [limit],
        )

    def audit_log(self, limit: int = 500) -> pd.DataFrame:
        return self._frame(
            """SELECT created_at AS FECHA, entity_type AS ENTIDAD, entity_id AS REFERENCIA,
                      action AS ACCION, user_name AS USUARIO, detail AS DETALLE
               FROM audit_events ORDER BY created_at DESC LIMIT ?""",
            [limit],
        )

    def backup_bytes(self) -> bytes:
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as temp:
            temp_path = Path(temp.name)
        try:
            source = sqlite3.connect(self.database_path)
            target = sqlite3.connect(temp_path)
            try:
                source.backup(target)
            finally:
                target.close()
                source.close()
            return temp_path.read_bytes()
        finally:
            temp_path.unlink(missing_ok=True)

    def backup_to(self, destination: str | Path) -> Path:
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        source = sqlite3.connect(self.database_path)
        target = sqlite3.connect(destination)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        return destination

    def system_health(self) -> dict:
        with self.connection() as conn:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            tables = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            ).fetchone()[0]
            return {
                "database": str(self.database_path),
                "integrity": integrity,
                "tables": tables,
                "products": conn.execute("SELECT COUNT(*) FROM products WHERE active = 1").fetchone()[0],
                "requisitions": conn.execute("SELECT COUNT(*) FROM requisitions").fetchone()[0],
                "movements": conn.execute("SELECT COUNT(*) FROM inventory_movements").fetchone()[0],
                "events": conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0],
                "size_bytes": self.database_path.stat().st_size if self.database_path.exists() else 0,
            }

    def _frame(self, query: str, params: list | tuple = ()) -> pd.DataFrame:
        with self.connection() as conn:
            return pd.read_sql_query(query, conn, params=params)

    @staticmethod
    def _audit(
        conn,
        entity_type: str,
        entity_id: str,
        action: str,
        user_name: str,
        detail: str,
        created_at: str | None = None,
    ) -> None:
        conn.execute(
            """INSERT INTO audit_events
               (created_at, entity_type, entity_id, action, user_name, detail)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                created_at or datetime.now().isoformat(timespec="seconds"),
                entity_type,
                entity_id,
                action,
                user_name,
                detail,
            ),
        )

    @staticmethod
    def _text(value) -> str:
        if pd.isna(value):
            return ""
        return str(value).strip()

    @staticmethod
    def _number(value) -> float:
        number = pd.to_numeric(value, errors="coerce")
        return 0.0 if pd.isna(number) else float(number)
