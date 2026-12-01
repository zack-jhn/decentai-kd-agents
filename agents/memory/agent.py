"""The Memory agent: what the assistant remembers about a person between chats (see manifest.yaml and README.md).

Stateless: every memory is a record the platform keeps for the person, reached through ``call.records`` and held
at each call to what the function declared. Nothing is cached between calls, so a memory the person edits by hand
is read as they left it.
"""

from standard import AgentBase

from .tools import MemoryTool


class MemoryAgent(AgentBase):
    def tools(self):
        return [MemoryTool(self)]
