from django.test import SimpleTestCase, override_settings

from cloudinary_storage.storage import MediaCloudinaryStorage


class CloudinaryMediaURLTests(SimpleTestCase):
    @override_settings(
        MEDIA_URL='/media/',
        CLOUDINARY_STORAGE={
            'CLOUD_NAME': 'test-cloud',
            'API_KEY': 'test-api-key',
            'API_SECRET': 'test-api-secret',
            'PREFIX': '',
        },
    )
    def test_media_url_uses_existing_public_id_without_media_prefix(self):
        url = MediaCloudinaryStorage().url(
            'courses/Modern_JavaScript_Development.jpg'
        )

        self.assertIn(
            '/courses/Modern_JavaScript_Development.jpg',
            url,
        )
        self.assertNotIn('/media/', url)
