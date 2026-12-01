"""The Images agent: pictures made from words, changed by words, and resized or converted (see manifest.yaml and
README.md).

Stateless: nothing is kept between calls but the provider keys a person typed on the platform's form, which the
platform keeps, encrypted, and hands over only when a call is about to use one. Every picture it makes is handed
to the chat as a file.
"""

from standard import AgentBase

from .tools import ImageTool


class ImagesAgent(AgentBase):
    def tools(self):
        return [ImageTool(self)]
