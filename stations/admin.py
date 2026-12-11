from django.contrib import admin
from django.contrib.gis.admin import GISModelAdmin

from stations.models import Station

READ_ONLY_CONTEXT = {
    "show_save": False,
    "show_save_and_continue": False,
    "show_save_and_add_another": False,
    "show_delete": False,
}


@admin.register(Station)
class StationAdmin(GISModelAdmin):
    """Read-only map browser: station data is managed only by load_stations.

    The change page is kept (for GET requests) because it renders the location
    on a map; every field is disabled and nothing can be saved or deleted.
    """

    list_display = ("opis_id", "name", "city", "state", "price", "is_active")
    list_filter = ("is_active", "state", "geocode_source")
    search_fields = ("=opis_id", "name", "city")
    readonly_fields = ("updated_at",)
    ordering = ("opis_id",)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        # Open the (disabled) change form to anyone who may view stations, so
        # view-only staff also get the map; writes are always refused.
        is_read = request.method in ("GET", "HEAD")
        return is_read and self.has_view_permission(request, obj)

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        for field in form.base_fields.values():
            field.disabled = True
        return form

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        extra_context = {**(extra_context or {}), **READ_ONLY_CONTEXT}
        return super().changeform_view(request, object_id, form_url, extra_context)
