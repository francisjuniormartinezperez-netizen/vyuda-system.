# Guía de presentación de Vyuda System

## Preparación

1. Ejecuta `INICIAR_SISTEMA.bat`.
2. Abre `http://127.0.0.1:5000`.
3. Usa pantalla completa en el navegador.
4. Mantén disponible el respaldo de `data/backups/`.

## Recorrido recomendado: 5 minutos

### 1. Resumen ejecutivo

Muestra requisiciones del día, pendientes, completadas, cumplimiento, consumo por estación y productos críticos.

### 2. Nueva requisición

Selecciona una estación para enseñar su catálogo específico. Filtra por almacén, busca un producto y muestra su disponibilidad antes de agregarlo.

### 3. Centro de despacho

Abre una requisición pendiente. Explica los estados, la prioridad y el descuento automático de la cantidad realmente entregada.

### 4. Inventario

Muestra alertas, existencias y ajustes documentados. Cada modificación queda registrada en el kardex.

### 5. Reportes y trazabilidad

Filtra el período, enseña consumo y cumplimiento, y menciona las exportaciones Excel/PDF. Abre Trazabilidad para mostrar usuario, fecha y saldo.

## Mensaje comercial

Vyuda System centraliza solicitudes, despacho, inventario y auditoría. Reduce requisiciones informales, errores de entrega y falta de visibilidad para gerencia.

## Preguntas frecuentes

**¿Puede trabajar con PostgreSQL o SQL Server?**

Sí. La lógica de datos está separada de la interfaz. Esta versión local usa SQLite para facilitar la instalación.

**¿Pueden acceder varias estaciones?**

Sí. Cada estación dispone de su propio catálogo y la aplicación puede alojarse en un servidor de la red del restaurante.

**¿Descuenta inventario?**

Sí. Solo descuenta la cantidad confirmada durante el despacho.

**¿Existe auditoría?**

Sí. Registra creación, estados, ajustes, despachos, usuario, fecha y referencia.

**¿Se puede respaldar?**

Sí. Administración permite descargar una copia íntegra de la base.

## Evita durante la demostración

- No ejecutes `preparar_demo.py` nuevamente.
- No reemplaces `data/vyuda_system.db`.
- Mantén abierta la ventana de inicio mientras presentas.
