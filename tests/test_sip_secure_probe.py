"""Offline classification of explicit media-negotiation evidence only."""
import unittest
from types import SimpleNamespace
from scripts.probar_sip_seguro import explicit_media_rejection


class MediaRejection(unittest.TestCase):
    def test_timeout_with_sip_metadata_is_inconclusive(self):
        error=TimeoutError();error.metadata={'sip_status_code':'488'}
        self.assertFalse(explicit_media_rejection(error,positive_verified=True))

    def test_negotiation_status_requires_previous_encrypted_positive(self):
        for status in ('415','488','606'):
            error=SimpleNamespace(code='unknown',metadata={'sip_status_code':status})
            self.assertTrue(explicit_media_rejection(error,positive_verified=True))
            self.assertFalse(explicit_media_rejection(error,positive_verified=False))

    def test_auth_cancel_timeout_and_missing_metadata_are_inconclusive(self):
        for error in (SimpleNamespace(code='permission_denied',metadata={'sip_status_code':'403'}),
            SimpleNamespace(code='canceled',metadata={'sip_status_code':'488'}),
            SimpleNamespace(code='canceled',metadata={}),
            SimpleNamespace(code='deadline_exceeded',metadata={'sip_status_code':'488'}),TimeoutError(),
            SimpleNamespace(code='unknown',metadata={}),
            SimpleNamespace(code='unknown',metadata={'sip_status':'488'})):
            with self.subTest(error=error):self.assertFalse(explicit_media_rejection(error,positive_verified=True))
