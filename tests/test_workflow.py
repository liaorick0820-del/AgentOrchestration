from src.orchestrator.workflow import StepStatus, WorkflowManager, WorkflowStep


class TestWorkflowConditionSafety:
    def setup_method(self):
        self.manager = WorkflowManager()

    def test_safe_condition_runs_handler(self):
        workflow = self.manager.create_workflow("safe")
        calls = []
        step = WorkflowStep(
            "guarded",
            lambda: calls.append("ran") or "ok",
            condition=lambda: True,
        )
        workflow.add_step(step)

        assert self.manager.execute_workflow(workflow.id)
        assert calls == ["ran"]
        assert step.status is StepStatus.COMPLETED
        assert step.result == "ok"
        assert workflow.audit_log == []

    def test_false_condition_skips_without_running_handler(self):
        workflow = self.manager.create_workflow("skip")
        calls = []
        step = WorkflowStep(
            "guarded",
            lambda: calls.append("ran"),
            condition=lambda: False,
        )
        workflow.add_step(step)

        assert self.manager.execute_workflow(workflow.id)
        assert calls == []
        assert step.status is StepStatus.SKIPPED
        assert workflow.status is StepStatus.COMPLETED
        assert workflow.audit_log[-1]["event"] == "condition_skipped"

    def test_condition_side_effect_is_rejected_and_lifecycle_is_restored(self):
        workflow = self.manager.create_workflow("side-effect")
        calls = []
        step = WorkflowStep("guarded", lambda: calls.append("ran"))
        workflow.add_step(step)

        def condition_with_side_effect():
            step.status = StepStatus.COMPLETED
            workflow.status = StepStatus.COMPLETED
            return True

        step.condition = condition_with_side_effect

        assert not self.manager.execute_workflow(workflow.id)
        assert calls == []
        assert step.result is None
        assert step.status is StepStatus.FAILED
        assert (
            step.error
            == "condition evaluation changed workflow lifecycle state"
        )
        assert workflow.status is StepStatus.FAILED
        assert workflow.audit_log[-1] == {
            "event": "condition_rejected",
            "step_id": step.id,
            "step_name": "guarded",
            "reason": "condition changed workflow lifecycle state",
        }

    def test_condition_exception_is_sanitized(self):
        workflow = self.manager.create_workflow("exception")
        sensitive_value = "sensitive-runtime-value"
        step = WorkflowStep(
            "guarded",
            lambda: None,
            condition=lambda: (_ for _ in ()).throw(
                RuntimeError(sensitive_value)
            ),
        )
        workflow.add_step(step)

        assert not self.manager.execute_workflow(workflow.id)
        assert step.status is StepStatus.FAILED
        assert step.error == "condition evaluation failed"
        assert sensitive_value not in str(workflow.audit_log)
        assert (
            workflow.audit_log[-1]["reason"]
            == "condition raised an exception"
        )
