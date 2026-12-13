-- Wake the controller after COMMIT, including API writes in another process.
-- PostgreSQL coalesces identical channel/payload notifications per transaction.
CREATE FUNCTION algoos_notify_work() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('algoos_work', TG_ARGV[0]);
    RETURN NULL;
END;
$$;

CREATE TRIGGER outbox_work AFTER INSERT ON outbox
FOR EACH STATEMENT EXECUTE FUNCTION algoos_notify_work('outbox');

CREATE TRIGGER submission_work AFTER UPDATE ON submissions
FOR EACH STATEMENT EXECUTE FUNCTION algoos_notify_work('dispatch');

CREATE TRIGGER case_work AFTER UPDATE ON submission_cases
FOR EACH STATEMENT EXECUTE FUNCTION algoos_notify_work('dispatch');

CREATE TRIGGER node_work AFTER INSERT OR UPDATE ON eval_nodes
FOR EACH STATEMENT EXECUTE FUNCTION algoos_notify_work('dispatch');

CREATE INDEX submission_cases_inflight_node_idx ON submission_cases(target_node_id)
WHERE state IN ('DISPATCHED', 'PENDING_SPECIAL', 'CANCELLED');

CREATE INDEX submission_cases_ready_file_idx ON submission_cases(file_id)
WHERE state = 'READY';
