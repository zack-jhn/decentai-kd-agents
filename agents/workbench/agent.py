"""The Workbench agent: a folder that stays, files written as given, commands run as given (see manifest.yaml and
README.md).

There is no model in it. The chat's model decides what to write and what to run; this agent does exactly that and
says what happened. What it keeps between calls is a folder in its home; what outlives the process is that folder's
snapshot, in the person's own records.

The bench is the agent's and not a tool's: every tool works in the same workspaces.
"""

from standard import AgentBase

from .tools import Bench, FilesTool, ShellTool, WorkspaceTool


class WorkbenchAgent(AgentBase):
    def __init__(self):
        self.bench = Bench()
        super().__init__()

    def tools(self):
        return [FilesTool(self), ShellTool(self), WorkspaceTool(self)]
