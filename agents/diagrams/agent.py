"""The Diagrams agent: flowcharts, charts, timelines and sequence diagrams drawn in the program itself (see
manifest.yaml and README.md).

Stateless, with no network and no model: the call says what the diagram holds, and where everything goes is
worked out in code and painted with Pillow. The same inputs always give the same picture.
"""

from standard import AgentBase

from .tools import DiagramTool


class DiagramsAgent(AgentBase):
    def tools(self):
        return [DiagramTool(self)]
