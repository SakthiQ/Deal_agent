"""Multi-agent deal review pipeline.

Seven agents, run in order by a LangGraph orchestrator, review one loan agreement
against a YAML credit policy. Every term, verdict and risk points to the page,
section and clause it came from, or is marked missing and escalated.
"""

__version__ = "0.1.0"
