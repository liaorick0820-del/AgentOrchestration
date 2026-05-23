from src.orchestrator.workflow import StepStatus, WorkflowManager, WorkflowStep


class TestWorkflowCompensation:
    def setup_method(self):
        self.manager = WorkflowManager()

    def test_workflow_runs_steps_without_compensation_on_success(self):
        workflow = self.manager.create_workflow("success")
        calls = []

        workflow.add_step(
            WorkflowStep("first", lambda: calls.append("first"))
        )
        workflow.add_step(
            WorkflowStep("second", lambda: calls.append("second"))
        )

        assert self.manager.execute_workflow(workflow.id)
        assert calls == ["first", "second"]
        assert workflow.status is StepStatus.COMPLETED
        assert workflow.audit_log == []

    def test_failed_step_compensates_and_blocks_downstream(self):
        workflow = self.manager.create_workflow("rollback")
        calls = []

        first = WorkflowStep(
            "first",
            lambda: calls.append("first") or "first-result",
            compensation=lambda result: calls.append(f"undo:{result}"),
        )
        second = WorkflowStep(
            "second",
            lambda: (_ for _ in ()).throw(RuntimeError("boom")),
        )
        third = WorkflowStep("third", lambda: calls.append("third"))

        workflow.add_step(first).add_step(second).add_step(third)

        assert not self.manager.execute_workflow(workflow.id)
        assert calls == ["first", "undo:first-result"]
        assert workflow.status is StepStatus.FAILED
        assert first.status is StepStatus.COMPENSATED
        assert second.status is StepStatus.FAILED
        assert third.status is StepStatus.SKIPPED
        assert [entry["event"] for entry in workflow.audit_log] == [
            "step_failed",
            "compensation_completed",
            "downstream_blocked",
        ]

    def test_partial_rollback_blocks_downstream_without_leaking_private_error(
        self,
    ):
        workflow = self.manager.create_workflow("partial-rollback")
        calls = []
        private_value = "private-runtime-detail"

        first = WorkflowStep(
            "first",
            lambda: calls.append("first") or "first-result",
            compensation=lambda result: (_ for _ in ()).throw(
                RuntimeError(private_value)
            ),
        )
        second = WorkflowStep(
            "second",
            lambda: (_ for _ in ()).throw(RuntimeError("handler failed")),
        )
        third = WorkflowStep("third", lambda: calls.append("third"))

        workflow.add_step(first).add_step(second).add_step(third)

        assert not self.manager.execute_workflow(workflow.id)
        assert calls == ["first"]
        assert first.status is StepStatus.COMPENSATION_FAILED
        assert second.status is StepStatus.FAILED
        assert third.status is StepStatus.SKIPPED
        assert private_value not in str(workflow.audit_log)
        assert workflow.audit_log[-2]["event"] == "compensation_failed"
        assert workflow.audit_log[-1]["event"] == "downstream_blocked"
