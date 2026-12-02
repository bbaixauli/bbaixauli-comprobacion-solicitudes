from django.urls import path

from config.salud import salud

urlpatterns = [path("salud/", salud, name="salud")]
