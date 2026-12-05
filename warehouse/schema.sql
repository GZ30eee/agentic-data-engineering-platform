-- Generated from warehouse/db.py:  python -m warehouse.db > warehouse/schema.sql

CREATE TABLE agent_events (
	id SERIAL NOT NULL, 
	ts TIMESTAMP WITHOUT TIME ZONE, 
	run_id VARCHAR(36), 
	node VARCHAR(64), 
	level VARCHAR(10), 
	message TEXT, 
	detail_json TEXT, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_agent_events_run_id ON agent_events (run_id);

CREATE TABLE clean_sales (
	transaction_id TEXT NOT NULL, 
	customer_id TEXT NOT NULL, 
	product_id TEXT, 
	product_name TEXT, 
	country TEXT, 
	quantity FLOAT NOT NULL, 
	unit_price FLOAT NOT NULL, 
	total_amount FLOAT NOT NULL, 
	transaction_date VARCHAR(10) NOT NULL, 
	_source_file VARCHAR(255), 
	_loaded_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now()
);

CREATE INDEX ix_clean_sales__source_file ON clean_sales (_source_file);

CREATE TABLE dq_reports (
	id SERIAL NOT NULL, 
	run_id VARCHAR(36) NOT NULL, 
	file_name VARCHAR(255), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	updated_at TIMESTAMP WITHOUT TIME ZONE, 
	score_before FLOAT, 
	score_after FLOAT, 
	profile_json TEXT, 
	anomalies_json TEXT, 
	plan_json TEXT, 
	result_json TEXT, 
	report_md TEXT, 
	PRIMARY KEY (id), 
	UNIQUE (run_id)
);

CREATE TABLE pipeline_runs (
	id SERIAL NOT NULL, 
	run_id VARCHAR(36) NOT NULL, 
	file_name VARCHAR(255), 
	status VARCHAR(32), 
	attempt INTEGER, 
	started_at TIMESTAMP WITHOUT TIME ZONE, 
	finished_at TIMESTAMP WITHOUT TIME ZONE, 
	rows_in INTEGER, 
	rows_clean INTEGER, 
	rows_quarantined INTEGER, 
	quality_before FLOAT, 
	quality_after FLOAT, 
	message TEXT, 
	error TEXT, 
	PRIMARY KEY (id), 
	UNIQUE (run_id)
);

CREATE INDEX ix_pipeline_runs_file_name ON pipeline_runs (file_name);

CREATE TABLE proposals (
	id SERIAL NOT NULL, 
	run_id VARCHAR(36), 
	file_name VARCHAR(255), 
	kind VARCHAR(20), 
	status VARCHAR(20), 
	risk VARCHAR(10), 
	created_at TIMESTAMP WITHOUT TIME ZONE, 
	decided_at TIMESTAMP WITHOUT TIME ZONE, 
	decided_by VARCHAR(100), 
	decision_note TEXT, 
	rationale TEXT, 
	plan_json TEXT, 
	sql_json TEXT, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_proposals_run_id ON proposals (run_id);

CREATE TABLE quarantine_sales (
	transaction_id TEXT, 
	customer_id TEXT, 
	product_id TEXT, 
	product_name TEXT, 
	country TEXT, 
	quantity FLOAT, 
	unit_price FLOAT, 
	transaction_date VARCHAR(10), 
	_source_file VARCHAR(255), 
	_row_id INTEGER, 
	reason VARCHAR(64), 
	_quarantined_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now()
);

CREATE INDEX ix_quarantine_sales__source_file ON quarantine_sales (_source_file);

CREATE TABLE raw_sales (
	transaction_id TEXT, 
	customer_id TEXT, 
	product_id TEXT, 
	product_name TEXT, 
	quantity TEXT, 
	unit_price TEXT, 
	transaction_date TEXT, 
	country TEXT, 
	_source_file VARCHAR(255), 
	_row_id INTEGER, 
	_ingested_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now()
);

CREATE INDEX ix_raw_sales__source_file ON raw_sales (_source_file);

CREATE TABLE stg_sales (
	transaction_id TEXT, 
	customer_id TEXT, 
	product_id TEXT, 
	product_name TEXT, 
	country TEXT, 
	quantity FLOAT, 
	unit_price FLOAT, 
	transaction_date VARCHAR(10), 
	_source_file VARCHAR(255), 
	_row_id INTEGER
);

