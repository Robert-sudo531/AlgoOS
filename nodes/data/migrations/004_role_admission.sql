-- Nullable fields preserve explicit legacy/dynamic nodes; roles mode filters
-- registered nodes against its roster and observed per-instance resource proof.
ALTER TABLE eval_nodes ADD COLUMN machine_id text;
ALTER TABLE eval_nodes ADD COLUMN resource_profile_sha256 text;
ALTER TABLE eval_nodes ADD COLUMN runtime_api integer CHECK (runtime_api IS NULL OR runtime_api > 0);
ALTER TABLE eval_nodes ADD COLUMN runtime_cpu_quota_us bigint
    CHECK (runtime_cpu_quota_us IS NULL OR runtime_cpu_quota_us > 0);
ALTER TABLE eval_nodes ADD COLUMN runtime_cpu_period_us bigint
    CHECK (runtime_cpu_period_us IS NULL OR runtime_cpu_period_us > 0);
ALTER TABLE eval_nodes ADD COLUMN runtime_memory_max_bytes bigint
    CHECK (runtime_memory_max_bytes IS NULL OR runtime_memory_max_bytes > 0);
ALTER TABLE eval_nodes ADD COLUMN admission_error text;
