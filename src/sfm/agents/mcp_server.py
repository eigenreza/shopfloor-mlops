"""MCP server exposing the plant tools, so the web assistant, the CI audit and any MCP client
use the same tools.

Run as a standalone server (stdio):  python -m sfm.agents.mcp_server
In-process, the assistant connects to it through an in-memory MCP session.
"""

from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from sfm.agents import tools as T


def build_server(data: T.PlantData | None = None, audit=None) -> FastMCP:
    data = data or T.PlantData(T.default_snapshot())
    mcp = FastMCP("shopfloor")

    def run(fn, **kw) -> str:
        try:
            return json.dumps(fn(data, **kw))
        except T.ToolError as e:
            return json.dumps({"error": str(e)})

    @mcp.tool(description=T.machine_status.__doc__)
    def machine_status() -> str:
        return run(T.machine_status)

    @mcp.tool(description=T.sensor_summary.__doc__)
    def sensor_summary(signal: str, window: str = "24h") -> str:
        return run(T.sensor_summary, signal=signal, window=window)

    @mcp.tool(description=T.alarm_list.__doc__)
    def alarm_list(period: str = "7d") -> str:
        return run(T.alarm_list, period=period)

    @mcp.tool(description=T.explain_alarm.__doc__)
    def explain_alarm(alarm_id: str) -> str:
        return run(T.explain_alarm, alarm_id=alarm_id)

    @mcp.tool(description=T.failure_history.__doc__)
    def failure_history() -> str:
        return run(T.failure_history)

    @mcp.tool(description=T.quality_report.__doc__)
    def quality_report(day: str) -> str:
        return run(T.quality_report, day=day)

    @mcp.tool(description=T.pipeline_status.__doc__)
    def pipeline_status() -> str:
        return run(T.pipeline_status)

    @mcp.tool(description=T.model_status.__doc__)
    def model_status() -> str:
        return run(T.model_status)

    @mcp.tool(description=T.runbook_search.__doc__)
    def runbook_search(query: str) -> str:
        return run(T.runbook_search, query=query)

    @mcp.tool(description=T.draft_work_order.__doc__)
    def draft_work_order(alarm_id: str, problem: str, suggested_action: str,
                         priority: str = "medium") -> str:
        return run(T.draft_work_order, alarm_id=alarm_id, problem=problem,
                   suggested_action=suggested_action, priority=priority)

    if audit is not None:
        @mcp.tool(description="Run the infrastructure and data audit checkers on the sample "
                              "plant repository and return their evidence.")
        def audit_evidence() -> str:
            return json.dumps(audit())

    return mcp


if __name__ == "__main__":
    build_server().run()
