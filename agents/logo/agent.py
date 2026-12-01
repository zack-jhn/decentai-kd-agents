"""The Logo agent: a simple logo drawn from a name, in the program itself (see manifest.yaml and README.md).

Stateless, with no network and no model: shapes and letters are drawn with Pillow from what the call asks for.
The same inputs always give the same picture.
"""

from standard import AgentBase

from .tools import LogoTool


class LogoAgent(AgentBase):
    def tools(self):
        return [LogoTool(self)]
