-- Stage 03.01: raw views over the current Parquet files.
-- Run from the project root (paths are relative). The manifest lists exactly one
-- current version per dataset/month, so superseded files on disk are ignored.

CREATE OR REPLACE TABLE manifest AS
SELECT * FROM read_csv('data/raw/manifest.csv', header = true, all_varchar = true);

CREATE OR REPLACE VIEW raw_emp AS
SELECT * FROM read_parquet('data/raw/employment/*.parquet', filename = true)
WHERE parse_filename(filename) IN (SELECT filename FROM manifest WHERE dataset = 'employment');

CREATE OR REPLACE VIEW raw_sep AS
SELECT * FROM read_parquet('data/raw/separations/*.parquet', filename = true)
WHERE parse_filename(filename) IN (SELECT filename FROM manifest WHERE dataset = 'separations');

CREATE OR REPLACE VIEW raw_acc AS
SELECT * FROM read_parquet('data/raw/accessions/*.parquet', filename = true)
WHERE parse_filename(filename) IN (SELECT filename FROM manifest WHERE dataset = 'accessions');
