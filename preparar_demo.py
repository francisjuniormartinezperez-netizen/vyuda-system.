from __future__ import annotations

import random
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from data_layer import InventoryRepository


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "data" / "vyuda_system.db"
BACKUPS = ROOT / "data" / "backups"


def main() -> None:
    repo = InventoryRepository(DATABASE)
    repo.import_master_if_empty(ROOT / "MAESTRO DE PRODUCTOS.xlsx")
    health = repo.system_health()
    if health["requisitions"]:
        raise SystemExit(
            "La base ya contiene requisiciones. No se agregaron datos demo para evitar mezclar información."
        )

    BACKUPS.mkdir(parents=True, exist_ok=True)
    backup = BACKUPS / f"antes_demo_{datetime.now():%Y%m%d_%H%M%S}.db"
    shutil.copy2(DATABASE, backup)

    products = repo.products()
    candidates = products[products["STOCK"] >= 20].head(36)
    if len(candidates) < 8:
        raise SystemExit("No hay suficientes productos con stock para preparar la demostración.")

    random.seed(42)
    stations = ["Parrilla", "Pasta", "Pantry", "Freidor", "Bar", "Repostería"]
    requesters = ["Ana Gómez", "Carlos Pérez", "Laura Méndez", "Miguel Santos", "Sofía Reyes"]
    priorities = ["Normal", "Normal", "Normal", "Urgente", "Evento", "Reposición"]
    statuses = ["Completada"] * 10 + ["Parcial"] * 3 + ["Pendiente"] * 3 + ["En proceso"] * 2

    for index, final_status in enumerate(statuses):
        chosen = candidates.sample(n=random.randint(2, 4), random_state=100 + index)
        items = [
            {
                "id": int(row["id"]),
                "quantity": float(random.randint(1, 4)),
            }
            for _, row in chosen.iterrows()
        ]
        requester = random.choice(requesters)
        req_id = repo.create_requisition(
            {
                "requester": requester,
                "station": random.choice(stations),
                "shift": random.choice(["Mañana", "Tarde", "Noche"]),
                "priority": random.choice(priorities),
                "comment": "Datos preparados para demostración ejecutiva.",
            },
            items,
        )

        created_at = datetime.now() - timedelta(
            days=0 if index < 5 else random.randint(1, 12),
            hours=random.randint(0, 8),
        )
        with repo.connection() as conn:
            conn.execute(
                "UPDATE requisitions SET created_at = ?, updated_at = ? WHERE id = ?",
                (created_at.isoformat(timespec="seconds"), created_at.isoformat(timespec="seconds"), req_id),
            )

        if final_status in ("En proceso", "Parcial", "Completada"):
            repo.start_requisition(req_id, "María Almacén")
        if final_status in ("Parcial", "Completada"):
            _, detail = repo.requisition_detail(req_id)
            quantities = {}
            for _, item in detail.iterrows():
                requested = float(item["SOLICITADO"])
                quantities[int(item["id"])] = requested if final_status == "Completada" else max(0.5, requested / 2)
            repo.dispatch(req_id, quantities, "María Almacén", "Entrega preparada para demostración.")

    print("Datos demo creados correctamente.")
    print(f"Respaldo previo: {backup}")
    print("Inicia la aplicación con: streamlit run requisiciones.py")


if __name__ == "__main__":
    main()
