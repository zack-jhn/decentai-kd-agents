"""The Web Tools agent: the public web, searched and read (see manifest.yaml and README.md).

Stateless: nothing is kept between calls but the provider keys a person typed on the platform's form, which the
platform keeps, encrypted, and hands over only when a call is about to use one.
"""

from standard import AgentBase

from .tools import WebTool


class WebToolsAgent(AgentBase):
    def tools(self):
        return [WebTool(self)]
