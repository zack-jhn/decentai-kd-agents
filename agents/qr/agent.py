"""The QR agent: QR codes for links, Wi-Fi, contacts, emails and events, drawn in the program itself (see
manifest.yaml and README.md).

Stateless, with no network and no model: the call says what the code holds and how it should look, the code is
worked out with segno and painted with Pillow. The same inputs always give the same picture.
"""

from standard import AgentBase

from .tools import QrTool


class QrAgent(AgentBase):
    def tools(self):
        return [QrTool(self)]
