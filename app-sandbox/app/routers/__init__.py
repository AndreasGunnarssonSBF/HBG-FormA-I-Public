"""API-routrar för app-sandbox (uppdelade ur main.py per domän).

Submodulerna importeras här så att `app.routers.<domän>.router` är åtkomlig
direkt efter `from . import routers` i main.py.

VIKTIGT: `runtime` (som äger catch-all-serveringen /app/{project_id}/{path:path})
måste inkluderas SIST i main.py, annars skuggar den de specifika /app/-routerna."""
from . import behorighet, dataimport, extern, fn, github, manage, rum, runtime, sharing  # noqa: F401
