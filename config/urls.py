from re import escape
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path

from performance.views.evidence import LegacyEvidenceFileView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('accounts/', include('accounts.urls')),
    path('api/', include('api.urls')),
    path('', include('performance.urls')),
]

media_url = urlsplit(settings.MEDIA_URL)
if media_url.path.strip('/') and not (media_url.scheme or media_url.netloc):
    urlpatterns.append(re_path(
        rf'^{escape(media_url.path.strip("/"))}/(?P<path>.+)$', LegacyEvidenceFileView.as_view(),
    ))
