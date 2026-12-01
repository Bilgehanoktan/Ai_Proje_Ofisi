-- Reused only by the disposable SQL fixture runner.
\i scripts/verification/clock_epoch_sample_probe.sql
CREATE ROLE office_probe_transport LOGIN NOSUPERUSER NOBYPASSRLS;
GRANT company_transport_r54 TO office_probe_transport;

DO $probe$
DECLARE
    project company.projects%ROWTYPE;
    owner_id uuid;
    session_id uuid := gen_random_uuid();
    session_token text := gen_random_uuid()::text || gen_random_uuid()::text;
    lock_id bigint;
    grant_id uuid;
    operation text;
    nonce uuid;
    request jsonb;
    receipt jsonb;
    replay jsonb;
    objective_id uuid;
    expected_plan_id uuid;
    production_id uuid;
    qa_id uuid;
    project_revision bigint;
BEGIN
    SELECT * INTO STRICT project FROM company.projects;
    SELECT human_id INTO STRICT owner_id FROM company_private.r57_clock_policy_authority;
    INSERT INTO company_private.scope_lock_registry(rank,identity_key)
        VALUES (2,jsonb_build_object('kind','SESSION','tenant_id',project.tenant_id,'session_id',session_id))
        RETURNING scope_lock_registry.lock_id INTO lock_id;
    INSERT INTO company.sessions(tenant_id,id,principal_id,token_hash,expires_at)
        VALUES(project.tenant_id,session_id,owner_id,encode(sha256(convert_to(session_token,'UTF8')),'hex'),
               clock_timestamp()+interval '5 minutes');
    INSERT INTO company.authority_scope_heads(tenant_id,scope_kind,scope_ref,session_id,epoch,lock_id,revision)
        VALUES(project.tenant_id,'SESSION',session_id,session_id,0,lock_id,0);

    FOREACH operation IN ARRAY ARRAY['objectives.create','plans.create','tasks.create'] LOOP
        UPDATE company_private.operation_permissions SET approved_policy_digest=repeat('b',64), policy_revision=1
            WHERE operation_id=operation;
        INSERT INTO company.project_grants(tenant_id,project_id,principal_id,permission,revision,valid_from,valid_until,
                                           granted_by,grant_id,base_permission)
            SELECT project.tenant_id,project.id,owner_id,op.permission,1,clock_timestamp()-interval '1 minute',
                   clock_timestamp()+interval '5 minutes',owner_id,gen_random_uuid(),op.permission
            FROM company_private.operation_permissions op WHERE op.operation_id=operation
            RETURNING project_grants.grant_id INTO STRICT grant_id;
        SELECT revision INTO STRICT project_revision FROM company.projects WHERE id=project.id;
        request := jsonb_build_object('project_id',project.id,'idempotency_key','office-fixture-'||operation,
                                      'correlation_id',gen_random_uuid());
        SET CONSTRAINTS company.r55_cp_require_finalized_command DEFERRED;
        SET SESSION AUTHORIZATION office_probe_transport;
        nonce := company_private.r54_context_enter(session_token,operation,project.id,'PROJECT',project.id,NULL,NULL,NULL,grant_id);
        CASE operation
        WHEN 'objectives.create' THEN
            receipt := company_private.r53_objectives_create(request || jsonb_build_object(
                'goal','Verify the office team dependency','constraints',jsonb_build_array('SOFTWARE'),
                'expected_outputs',jsonb_build_array('Verified title normalization')));
            objective_id := (receipt->>'result_ref')::uuid;
        WHEN 'plans.create' THEN
            receipt := company_private.r54_plans_create(request || jsonb_build_object(
                'objective_id',objective_id,'expected_revision',project_revision,'assumptions',jsonb_build_array('fixture'),
                'acceptance_criteria',jsonb_build_array('Verify output')));
            expected_plan_id := (receipt->>'result_ref')::uuid;
        WHEN 'tasks.create' THEN
            request := request || jsonb_build_object('plan_id',expected_plan_id,'title','Production task','role_id','EXP-01',
                'acceptance_criteria',jsonb_build_array('Produce output'),'depends_on',jsonb_build_array());
            receipt := company_private.r54_tasks_create(request);
            production_id := (receipt->>'result_ref')::uuid;
            request := request || jsonb_build_object('idempotency_key','office-fixture-qa-task',
                'correlation_id',gen_random_uuid(),'title','Quality review','role_id','EXP-03',
                'depends_on',jsonb_build_array(production_id));
            receipt := company_private.r54_tasks_create(request);
            qa_id := (receipt->>'result_ref')::uuid;
            replay := company_private.r54_tasks_create(request);
            IF (replay->>'result_ref')::uuid IS DISTINCT FROM qa_id THEN
                RAISE EXCEPTION 'QA replay did not return its original task';
            END IF;
        END CASE;
        PERFORM company_private.r55_cp_context_exit(nonce);
        RESET SESSION AUTHORIZATION;
    END LOOP;

    IF expected_plan_id IS NULL OR production_id IS NULL OR qa_id IS NULL OR production_id=qa_id OR
        (SELECT count(*) FROM company.tasks t WHERE (t.tenant_id,t.project_id,t.plan_id) =
            (project.tenant_id,project.id,expected_plan_id)) <> 2 OR NOT EXISTS (
            SELECT FROM company.task_dependencies d WHERE (d.tenant_id,d.project_id,d.task_id,d.depends_on_task_id) =
                (project.tenant_id,project.id,qa_id,production_id)
        ) THEN
        RAISE EXCEPTION 'Office plan or QA dependency readback mismatch';
    END IF;
END $probe$;
SELECT 'OFFICE_PLAN_TASK_DEPENDENCY_REPLAY_PASS';
