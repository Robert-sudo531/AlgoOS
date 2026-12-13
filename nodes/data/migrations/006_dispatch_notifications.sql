-- A dispatch already reserved capacity. Wake on release/requeue instead.
DROP TRIGGER case_work ON submission_cases;
CREATE TRIGGER case_work AFTER UPDATE OF state ON submission_cases
FOR EACH ROW WHEN (OLD.state IS DISTINCT FROM NEW.state AND NEW.state <> 'DISPATCHED')
EXECUTE FUNCTION algoos_notify_work('dispatch');

-- A stale sweep with no matching rows must not wake the dispatcher.
DROP TRIGGER node_work ON eval_nodes;
CREATE TRIGGER node_work AFTER INSERT OR UPDATE ON eval_nodes
FOR EACH ROW WHEN (NEW.role = 'eval')
EXECUTE FUNCTION algoos_notify_work('dispatch');
