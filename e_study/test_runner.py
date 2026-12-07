from decouple import config
from django.conf import settings
from django.test.runner import DiscoverRunner

from .settings import _postgres_database_from_url


class TestRunner(DiscoverRunner):
    def setup_databases(self, **kwargs):
        test_database_url = config('TEST_DATABASE_URL', default=None)
        if test_database_url is not None:
            settings.DATABASES['default'].update(
                _postgres_database_from_url(test_database_url)
            )
        return super().setup_databases(**kwargs)
