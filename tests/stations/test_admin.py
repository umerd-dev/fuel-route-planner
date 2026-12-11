from decimal import Decimal

from django.urls import reverse


def test_station_changelist_and_map_page_render(admin_client, make_station):
    station = make_station(10, -93.6, 41.6)

    changelist = admin_client.get(reverse("admin:stations_station_changelist"))
    change = admin_client.get(reverse("admin:stations_station_change", args=[station.pk]))

    assert changelist.status_code == 200
    assert b"STOP #10" in changelist.content
    assert change.status_code == 200
    assert b'id="id_location_map"' in change.content  # GIS map widget
    assert b'name="_save"' not in change.content


def test_station_admin_is_read_only(admin_client, make_station):
    station = make_station(11, -93.6, 41.6, price="3.199")
    change_url = reverse("admin:stations_station_change", args=[station.pk])

    post = admin_client.post(change_url, {"price": "0.01"})
    add = admin_client.get(reverse("admin:stations_station_add"))
    delete = admin_client.get(reverse("admin:stations_station_delete", args=[station.pk]))

    station.refresh_from_db()
    assert post.status_code == 403
    assert add.status_code == 403
    assert delete.status_code == 403
    assert station.price == Decimal("3.199")


def test_view_only_staff_see_the_map_but_cannot_save(client, django_user_model, make_station):
    from django.contrib.auth.models import Permission

    station = make_station(12, -93.6, 41.6)
    user = django_user_model.objects.create_user("viewer", password="x", is_staff=True)
    user.user_permissions.add(Permission.objects.get(codename="view_station"))
    client.force_login(user)
    change_url = reverse("admin:stations_station_change", args=[station.pk])

    assert b'id="id_location_map"' in client.get(change_url).content
    assert client.post(change_url, {"price": "0.01"}).status_code == 403


def test_search_by_opis_id_is_exact(admin_client, make_station):
    wanted = make_station(20, -93.6, 41.6)
    other = make_station(120, -93.6, 41.6)
    other.name = "OTHER STOP"  # so only the OPIS ID could match "20"
    other.save()

    response = admin_client.get(reverse("admin:stations_station_changelist"), {"q": "20"})

    assert list(response.context["cl"].result_list) == [wanted]
