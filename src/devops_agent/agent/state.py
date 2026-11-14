from typing import Any, TypedDict


class Incident(TypedDict, total=False):
    description: str
    namespace: str
    resource_type: str
    resource_name: str
    severity: str


class SubagentFinding(TypedDict, total=False):
    agent: str
    findings: list[dict[str, Any]]
    summary: str
    hypotheses: list[str]
    error: str


class InvestigationState(TypedDict, total=False):
    # Original incident context
    incident: Incident

    # Coordinator decisions
    next_agents: list[str]
    investigation_history: list[dict[str, Any]]
    investigation_complete: bool

    # Subagent findings
    kubernetes_evidence: list[dict[str, Any]]
    metrics_evidence: list[dict[str, Any]]
    logs_evidence: list[dict[str, Any]]
    subagent_findings: list[SubagentFinding]

    # Diagnosis
    root_causes: list[dict[str, Any]]
    report: dict[str, Any]