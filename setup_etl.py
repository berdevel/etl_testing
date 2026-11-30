import sqlite3
import csv
import json

# 1. Crear archivo origen CSV (Staging / Bronze) con datos sucios
ventas_crudas = [
    ["tx_id", "customer_id", "amount", "currency", "status", "tx_date"],
    ["TX001", "C100", "100.00", "USD", "APPROVED", "2026-11-20"],
    ["TX002", "C101", "500.00", "MXN", "APPROVED", "2026-11-20"],
    ["TX002", "C101", "500.00", "MXN", "APPROVED", "2026-11-20"], # Duplicado intencional
    ["TX003", "C102", "-50.00", "USD", "APPROVED", "2026-11-20"], # Monto negativo (inválido)
    ["TX004", "C100", "200.00", "USD", "REJECTED", "2026-11-20"], # Rechazada (no debe ir a Fact)
    ["TX005", "C999", "300.00", "MXN", "APPROVED", "2026-11-20"], # Cliente huérfano (no existe en dim)
    ["TX006", "", "150.00", "MXN", "APPROVED", "2026-11-20"],     # Customer NULL
]

with open("source_sales.csv", "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerows(ventas_crudas)

# 2. Crear archivo origen JSON (Catálogo de clientes)
clientes = [
    {"customer_id": "C100", "name": "Ana Lopez", "tier": "GOLD", "city": "Guadalajara"},
    {"customer_id": "C101", "name": "Carlos Ruiz", "tier": "SILVER", "city": "Zapopan"},
    {"customer_id": "C102", "name": "Maria Diaz", "tier": "BRONZE", "city": "Tlaquepaque"}
]

with open("source_customers.json", "w") as f:
    json.dump(clientes, f, indent=2)

# 3. Simular Base de Datos Data Warehouse (Star Schema)
conn = sqlite3.connect("dwh.db")
cur = conn.cursor()

cur.executescript("""
DROP TABLE IF EXISTS stg_sales;
DROP TABLE IF EXISTS dim_customer;
DROP TABLE IF EXISTS fact_sales;
DROP TABLE IF EXISTS etl_error_log;

CREATE TABLE stg_sales (
    tx_id TEXT, customer_id TEXT, amount REAL, currency TEXT, status TEXT, tx_date TEXT
);

CREATE TABLE dim_customer (
    customer_sk INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id TEXT,
    name TEXT,
    tier TEXT,
    city TEXT,
    is_current INTEGER,
    valid_from TEXT,
    valid_to TEXT
);

CREATE TABLE fact_sales (
    tx_id TEXT PRIMARY KEY,
    customer_sk INTEGER,
    amount_mxn REAL,
    tx_date TEXT
);

CREATE TABLE etl_error_log (
    tx_id TEXT,
    error_reason TEXT
);
""")

# Cargar Staging
with open("source_sales.csv", "r") as f:
    reader = csv.DictReader(f)
    for row in reader:
        cur.execute("INSERT INTO stg_sales VALUES (?, ?, ?, ?, ?, ?)",
                    (row["tx_id"], row["customer_id"], float(row["amount"]), row["currency"], row["status"], row["tx_date"]))

# Cargar Dimensión (SCD Tipo 2 inicial)
with open("source_customers.json", "r") as f:
    cust_data = json.load(f)
    for c in cust_data:
        cur.execute("INSERT INTO dim_customer (customer_id, name, tier, city, is_current, valid_from, valid_to) VALUES (?, ?, ?, ?, 1, '2026-01-01', '9999-12-31')",
                    (c["customer_id"], c["name"], c["tier"], c["city"]))

# Proceso ETL (Transform & Load con un BUG intencional en tipo de cambio para que lo encuentres)
# Regla de negocio: Tipo de cambio USD -> MXN = 20.0. Solo APPROVED. Sin duplicados. Monto > 0.
cur.execute("SELECT DISTINCT tx_id, customer_id, amount, currency, status, tx_date FROM stg_sales")
for tx_id, cust_id, amount, curr, status, tx_date in cur.fetchall():
    if status != "APPROVED":
        continue
    if not cust_id or amount <= 0:
        cur.execute("INSERT INTO etl_error_log VALUES (?, ?)", (tx_id, "Datos invalidos o nulos"))
        continue
    
    # Buscar Surrogate Key en Dimensión
    cur.execute("SELECT customer_sk FROM dim_customer WHERE customer_id = ? AND is_current = 1", (cust_id,))
    dim_row = cur.fetchone()
    if not dim_row:
        cur.execute("INSERT INTO etl_error_log VALUES (?, ?)", (tx_id, "Cliente huerfano"))
        continue
    
    # BUG INTENCIONAL: El desarrollador multiplicó USD por 18.5 en vez de 20.0
    amount_mxn = amount * 18.5 if curr == "USD" else amount
    cur.execute("INSERT INTO fact_sales VALUES (?, ?, ?, ?)", (tx_id, dim_row[0], amount_mxn, tx_date))

conn.commit()
conn.close()
print("Entorno ETL generado exitosamente: source_sales.csv, source_customers.json, dwh.db")