"""API-routrar för policy-tjänsten (uppdelade ur main.py per domän).

Submodulerna importeras här så att `app.routers.<domän>.router` är åtkomlig
direkt efter `from . import routers` i main.py."""
from . import (  # noqa: F401
    automation,
    bevakning,
    notify,
    admin,
    api_keys,
    api_v1,
    apps,
    classification,
    core,
    ethics,
    gallring,
    integrity,
    knowledge,
    needs,
    pages,
    profil,
    vem_ar_jag,
    behovsprocess,
    registry,
    reviews,
    support,
)
