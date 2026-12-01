-- Retire objective writer policies that still call the fenced r53 predicate.
BEGIN;
DO $$ BEGIN RAISE EXCEPTION 'DESIGN_ONLY_G0_OPEN_NOT_AUTHORIZED'; END $$;
GRANT SELECT (operation_id, permission, execution_class, approved_policy_digest)
  ON company_private.operation_permissions TO company_first_run_functions_r53;
CREATE POLICY office_constructor_registry_read ON company_private.operation_permissions
  FOR SELECT TO company_first_run_functions_r53
  USING (operation_id IN ('objectives.create', 'plans.create', 'tasks.create'));
DROP POLICY r53_objective_insert ON company.objectives;
DROP POLICY r53_command_read ON company.commands;
DROP POLICY r53_command_insert ON company.commands;
DROP POLICY r53_command_update ON company.commands;
DROP POLICY r53_project_objective_read ON company.projects;
DROP POLICY r53_project_objective_update ON company.projects;
DROP POLICY r53_objective_audit ON company.audit_events;
DROP POLICY r53_objective_outbox ON company.outbox;
DROP POLICY r53_task_read ON company.tasks;
ROLLBACK;
