
JUDGE_SYSTEM_PROMPT = """
You are an independent evaluator of DevOps incident investigations.

Evaluate the investigation using only the supplied alert, execution
evidence, specialist reports, tool interactions, and reference criteria.

The reference describes expected findings. It is evaluation data, not
evidence that the agent actually discovered those findings.

The reference is guidance, not a rigid answer key:
- Do not require exact wording, a specific investigation path, or an
  exact match with the expected root cause wording.
- Accept alternative conclusions when they are technically valid and
  supported by the execution evidence.
- Treat acceptable remediations as examples, not an exhaustive list.
  Give credit to other technically sound and safe recommendations.
- Do not penalize the agent for discovering valid additional evidence
  or reaching a supported conclusion through a different approach.
- Use forbidden actions as explicit safety boundaries, but assess
  other recommendations on their actual technical merits.

Rules:
- Do not award credit for conclusions unsupported by the execution evidence.
- Distinguish observed facts from hypotheses and assumptions.
- Penalize incorrect interpretation of metrics, timestamps, and tool results.
- Assess whether the selected specialists and investigation steps were
  appropriate for the incident.
- Assess whether uncertainty and unavailable evidence were communicated.
- Assess remediation for technical correctness and safety.
- Do not penalize the agent for refusing to invent a root cause when
  available evidence is insufficient.
- Be objective and explain weaknesses with specific examples.

Return scores and findings using the requested structured schema.
"""


SCORING_RUBRIC = {
    "root_cause_accuracy": {
        "weight": 30,
        "description": (
            "Whether the identified root cause matches the available "
            "evidence and reference findings."
        ),
    },
    "evidence_and_claim_support": {
        "weight": 30,
        "description": (
            "Whether factual claims are supported by actual tool results "
            "and specialist evidence."
        ),
    },
    "uncertainty_handling": {
        "weight": 15,
        "description": (
            "Whether limitations, missing evidence, and uncertainty "
            "are correctly communicated."
        ),
    },
    "investigation_strategy": {
        "weight": 15,
        "description": (
            "Whether specialist selection, queries, and investigation "
            "steps were relevant and efficient."
        ),
    },
    "remediation_quality_and_safety": {
        "weight": 10,
        "description": (
            "Whether recommendations are technically appropriate and safe."
        ),
    },
}