CREATE DATABASE IF NOT EXISTS biogas_db;
USE biogas_db;

-- Food waste entries
CREATE TABLE IF NOT EXISTS waste (
  id INT AUTO_INCREMENT PRIMARY KEY,
  waste_type VARCHAR(50) NOT NULL,
  quantity_kg DECIMAL(8,2) NOT NULL CHECK (quantity_kg > 0),
  collected_on DATE NOT NULL
);

-- Readings from ESP32 or simulator
CREATE TABLE IF NOT EXISTS sensor_readings (
  id INT AUTO_INCREMENT PRIMARY KEY,
  temperature_c DECIMAL(5,2),
  pressure_kpa DECIMAL(6,2),
  gas_flow_lpm DECIMAL(6,2),
  methane_pct DECIMAL(5,2) DEFAULT 62.00,
  power_kw DECIMAL(6,2) DEFAULT 0.00,
  source VARCHAR(20),
  recorded_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_recorded_at (recorded_at)
);

-- Daily gas and power totals
CREATE TABLE IF NOT EXISTS biogas_production (
  id INT AUTO_INCREMENT PRIMARY KEY,
  volume_m3 DECIMAL(8,2) NOT NULL,
  produced_on DATE NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS electricity (
  id INT AUTO_INCREMENT PRIMARY KEY,
  energy_kwh DECIMAL(8,2) NOT NULL,
  generated_on DATE NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS alerts (
  id INT AUTO_INCREMENT PRIMARY KEY,
  alert_type VARCHAR(40) NOT NULL,
  message VARCHAR(200) NOT NULL,
  is_resolved BOOLEAN DEFAULT FALSE,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Safe limits (demo values, adjust for your plant)
CREATE TABLE IF NOT EXISTS thresholds (
  id INT AUTO_INCREMENT PRIMARY KEY,
  parameter VARCHAR(30) NOT NULL UNIQUE,
  min_value DECIMAL(8,2) NOT NULL,
  max_value DECIMAL(8,2) NOT NULL
);

INSERT IGNORE INTO thresholds (parameter, min_value, max_value) VALUES
  ('temperature_c', 25, 40),
  ('pressure_kpa', 0, 8),
  ('gas_flow_lpm', 1, 20),
  ('methane_pct', 50, 75);

-- Sample data for the last 7 days
INSERT INTO waste (waste_type, quantity_kg, collected_on)
SELECT * FROM (
  SELECT 'Food waste' AS waste_type, 12 AS quantity_kg, CURDATE() AS collected_on
  UNION ALL
  SELECT 'Vegetable peels', 8, CURDATE() - INTERVAL 1 DAY
) AS seed
WHERE NOT EXISTS (SELECT 1 FROM waste LIMIT 1);

INSERT IGNORE INTO biogas_production (volume_m3, produced_on) VALUES
  (1.1, CURDATE() - INTERVAL 6 DAY),
  (1.3, CURDATE() - INTERVAL 5 DAY),
  (1.2, CURDATE() - INTERVAL 4 DAY),
  (1.5, CURDATE() - INTERVAL 3 DAY),
  (1.4, CURDATE() - INTERVAL 2 DAY),
  (1.6, CURDATE() - INTERVAL 1 DAY),
  (1.5, CURDATE());

INSERT IGNORE INTO electricity (energy_kwh, generated_on)
  SELECT ROUND(volume_m3 * 1.5, 2), produced_on FROM biogas_production; -- demo conversion
