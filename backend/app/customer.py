"""The one customer this demo serves.

There is no login: every request, agent tool and MCP call acts for this customer. Their orders, cart,
tickets and attachments are the only ones in the data files.
"""

from pydantic import BaseModel


class Profile(BaseModel):
    name: str
    email: str
    city: str
    address: str
    avatar: str  # an emoji, shown in the UI header


CUSTOMER = Profile(name="Vignesh", email="vignesh@example.com", city="Chennai",
                   address="12 Anna Salai, Teynampet, Chennai 600018", avatar="🧑")
