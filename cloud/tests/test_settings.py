import json

from base import CloudTestCase


class SettingsTests(CloudTestCase):
    def test_persona_preset_then_custom_override(self):
        self.seed_paired_desk()
        url = f"/v1/devices/{self.thing}/settings"
        response = self.portal.patch(url, json={"report_persona": "asian_parent"}, headers=self.guardian)
        self.assertEqual(response.status_code, 200, response.text)
        settings = response.json()
        self.assertEqual(settings["rules"]["spot_checks"], "frequent")
        self.assertEqual(settings["rules"]["evidence_photos"], {"off_task": True, "posture": True})
        self.assertFalse(settings["custom"])
        self.assertEqual(settings["sync"], "waiting_for_desk")

        desired, _ = self.shadows.get_settings(self.thing)
        self.shadows.client.update_thing_shadow(
            thingName=self.thing, shadowName="settings",
            payload=json.dumps({"state": {"reported": {"config_version": desired.config_version}}}).encode(),
        )
        response = self.portal.get(url, headers=self.guardian)
        self.assertEqual(response.json()["sync"], "applied")
        response = self.portal.patch(url, json={"spot_checks": "normal"}, headers=self.guardian)
        self.assertTrue(response.json()["custom"])
        self.assertEqual(response.json()["sync"], "waiting_for_desk")
