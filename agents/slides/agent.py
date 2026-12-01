"""The Slides agent: a presentation built as a PowerPoint file from what each slide says (see manifest.yaml and
README.md).

Stateless, with no network and no model: the call gives the words, the numbers and each slide's layout, and the
design is the program's. It also reads a deck brought into the chat, so one can be summarised or remade.
"""

from standard import AgentBase

from .tools import SlidesTool


class SlidesAgent(AgentBase):
    def tools(self):
        return [SlidesTool(self)]
