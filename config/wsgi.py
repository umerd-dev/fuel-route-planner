import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()

# Each worker loads the location resolver's reference data here, before
# its first request, instead of during it.
from routing.locations import preload  # noqa: E402

preload()
