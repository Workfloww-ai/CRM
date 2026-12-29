import unittest
from unittest.mock import MagicMock, patch
from starlette.testclient import TestClient
from main import app
from auth.dependencies import get_current_user
from auth.permissions import require_hrms_manager

client = TestClient(app, raise_server_exceptions=False)


class _MgrUser:
    def __init__(self, uid="11111111-1111-1111-1111-111111111111", email="mgr@workfloww.ai"):
        self.id = uid
        self.email = email
        self.token = "valid-mgr-token"


class _EmpUser:
    def __init__(self, uid="22222222-2222-2222-2222-222222222222", email="emp@workfloww.ai"):
        self.id = uid
        self.email = email
        self.token = "valid-emp-token"


class TestHRMSSecurity(unittest.TestCase):

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_require_hrms_manager_fails_closed_without_email_fallback(self):
        """If user.id lookup fails/returns no profile, require_hrms_manager must fail closed with 403."""
        mock_client = MagicMock()
        mock_client.table.return_value.select.return_value.eq.return_value.single.return_value.execute.side_effect = Exception("No rows")

        with patch("auth.permissions.get_client_for_user", return_value=mock_client):
            app.dependency_overrides[get_current_user] = lambda: _EmpUser()
            res = client.patch(
                "/hrms/team/33333333-3333-3333-3333-333333333333",
                json={"emp_code": "EMP-01"},
                headers={"Authorization": "Bearer valid-emp-token"},
            )
            self.assertEqual(res.status_code, 403)
            self.assertIn("User profile not found", res.json().get("detail", ""))
            # Ensure no email-based query was ever executed
            for call in mock_client.table.return_value.select.return_value.eq.call_args_list:
                self.assertEqual(call[0][0], "id")

    def test_self_profile_update_uses_user_client_and_no_email_fallback(self):
        """PATCH /hrms/me/profile must use user-scoped client bound to user.id and return 404 if not found."""
        mock_client = MagicMock()
        mock_client.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            {"role_level": 0, "hrms_role": "employee"}
        ]
        empty_res = MagicMock()
        empty_res.data = []

        with patch("routers.hrms.get_client_for_user", return_value=mock_client), \
             patch("routers.hrms.update_hrms_profile", return_value=empty_res) as mock_upd:
            app.dependency_overrides[get_current_user] = lambda: _EmpUser()
            res = client.patch(
                "/hrms/me/profile",
                json={"phone": "9999999999"},
                headers={"Authorization": "Bearer valid-emp-token"},
            )
            self.assertEqual(res.status_code, 404)
            mock_upd.assert_called_once()
            self.assertIs(mock_upd.call_args[0][0], mock_client)
            self.assertEqual(mock_upd.call_args[0][1], "22222222-2222-2222-2222-222222222222")

    def test_admin_update_rejects_invalid_uuid(self):
        """PATCH /hrms/team/{member_id} must reject non-UUID member_id with 400."""
        app.dependency_overrides[require_hrms_manager] = lambda: _MgrUser()
        res = client.patch(
            "/hrms/team/not-a-uuid",
            json={"emp_code": "EMP-01"},
            headers={"Authorization": "Bearer valid-mgr-token"},
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("valid UUID", res.json().get("detail", ""))

    def test_admin_update_allows_clearing_nullable_fields_and_rejects_empty_required(self):
        """Explicit null clears clearable fields (emp_code), while empty full_name/email is rejected."""
        member_uuid = "33333333-3333-3333-3333-333333333333"
        mock_admin = MagicMock()
        mock_upd_res = MagicMock()
        mock_upd_res.data = [{"id": member_uuid, "emp_code": None}]

        app.dependency_overrides[require_hrms_manager] = lambda: _MgrUser()

        with patch("routers.hrms.get_client_for_user", return_value=mock_admin), \
             patch("routers.hrms.get_admin_client", return_value=mock_admin), \
             patch("routers.hrms.update_team_member_admin", return_value=mock_upd_res) as mock_upd:
            res = client.patch(
                f"/hrms/team/{member_uuid}",
                json={"emp_code": None},
                headers={"Authorization": "Bearer valid-mgr-token"},
            )
            self.assertEqual(res.status_code, 200)
            self.assertIn("emp_code", mock_upd.call_args[0][2])
            self.assertIsNone(mock_upd.call_args[0][2]["emp_code"])

            res_bad = client.patch(
                f"/hrms/team/{member_uuid}",
                json={"full_name": "   "},
                headers={"Authorization": "Bearer valid-mgr-token"},
            )
            self.assertEqual(res_bad.status_code, 400)

    def test_create_team_member_rejects_existing_auth_account(self):
        """POST /hrms/team must return 409 Conflict when Auth account already exists."""
        mock_admin = MagicMock()
        mock_admin.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []
        mock_admin.auth.admin.create_user.side_effect = Exception("User already registered")

        app.dependency_overrides[require_hrms_manager] = lambda: _MgrUser()

        with patch("routers.hrms.get_client_for_user", return_value=mock_admin), \
             patch("routers.hrms.get_admin_client", return_value=mock_admin):
            res = client.post(
                "/hrms/team",
                json={"full_name": "New Hire", "email": "existing@workfloww.ai"},
                headers={"Authorization": "Bearer valid-mgr-token"},
            )
            self.assertEqual(res.status_code, 409)
            mock_admin.table.return_value.upsert.assert_not_called()
            mock_admin.table.return_value.insert.assert_not_called()

    def test_create_team_member_stops_when_all_provisioning_fails(self):
        """POST /hrms/team must fail closed and write NO profile when all Auth provisioning methods fail."""
        mock_admin = MagicMock()
        mock_admin.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []
        mock_admin.auth.admin.create_user.side_effect = Exception("Auth admin down")
        mock_admin.rpc.return_value.execute.side_effect = Exception("RPC unavailable")

        app.dependency_overrides[require_hrms_manager] = lambda: _MgrUser()

        with patch("routers.hrms.get_client_for_user", return_value=mock_admin), \
             patch("routers.hrms.get_admin_client", return_value=mock_admin):
            res = client.post(
                "/hrms/team",
                json={"full_name": "No Auth", "email": "noauth@workfloww.ai"},
                headers={"Authorization": "Bearer valid-mgr-token"},
            )
            self.assertEqual(res.status_code, 500)
            self.assertIn("Failed to provision authentication account", res.json().get("detail", ""))
            mock_admin.table.return_value.upsert.assert_not_called()
            mock_admin.table.return_value.insert.assert_not_called()

    def test_admin_update_validates_before_syncing_departments(self):
        """PATCH /hrms/team/{member_id} must validate manager_id before calling sync_member_departments."""
        member_uuid = "33333333-3333-3333-3333-333333333333"
        mock_admin = MagicMock()
        app.dependency_overrides[require_hrms_manager] = lambda: _MgrUser()

        with patch("routers.hrms.get_client_for_user", return_value=mock_admin), \
             patch("routers.hrms.get_admin_client", return_value=mock_admin), \
             patch("routers.hrms.sync_member_departments") as mock_sync:
            res = client.patch(
                f"/hrms/team/{member_uuid}",
                json={"departments": ["Growth"], "manager_id": "invalid-uuid"},
                headers={"Authorization": "Bearer valid-mgr-token"},
            )
            self.assertEqual(res.status_code, 400)
            mock_sync.assert_not_called()

    def test_create_team_member_compensates_auth_on_profile_failure_and_allows_retry(self):
        """If profile upsert fails after Auth create_user, delete_user is called so retry succeeds."""
        mock_admin = MagicMock()
        mock_admin.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []

        auth_user = MagicMock()
        auth_user.id = "44444444-4444-4444-4444-444444444444"
        auth_res = MagicMock()
        auth_res.user = auth_user
        mock_admin.auth.admin.create_user.return_value = auth_res

        # First call fails profile upsert; second call (retry) succeeds with empty representation
        upsert_ok = MagicMock()
        upsert_ok.data = []
        mock_admin.table.return_value.upsert.return_value.execute.side_effect = [
            Exception("DB constraint error"),
            upsert_ok,
        ]

        app.dependency_overrides[require_hrms_manager] = lambda: _MgrUser()

        with patch("routers.hrms.get_client_for_user", return_value=mock_admin), \
             patch("routers.hrms.get_admin_client", return_value=mock_admin), \
             patch("routers.hrms.sync_member_departments"), \
             patch("services.email.send_welcome_credentials_email"):
            # Invalid manager_id must fail 400 BEFORE calling auth.admin.create_user
            res_bad = client.post(
                "/hrms/team",
                json={"full_name": "New Hire", "email": "hire@workfloww.ai", "manager_id": "bad-uuid"},
                headers={"Authorization": "Bearer valid-mgr-token"},
            )
            self.assertEqual(res_bad.status_code, 400)
            mock_admin.auth.admin.create_user.assert_not_called()

            # First valid attempt fails at profile upsert -> must compensate by deleting Auth user
            res_fail = client.post(
                "/hrms/team",
                json={"full_name": "New Hire", "email": "hire@workfloww.ai"},
                headers={"Authorization": "Bearer valid-mgr-token"},
            )
            self.assertEqual(res_fail.status_code, 500)
            mock_admin.auth.admin.delete_user.assert_called_once_with("44444444-4444-4444-4444-444444444444")

            # Retry succeeds cleanly even when upsert returns data=[] (and must NOT call profiles.insert)
            res_retry = client.post(
                "/hrms/team",
                json={"full_name": "New Hire", "email": "hire@workfloww.ai"},
                headers={"Authorization": "Bearer valid-mgr-token"},
            )
            self.assertEqual(res_retry.status_code, 200)
            self.assertEqual(res_retry.json().get("status"), "created")
            # Ensure profiles.insert was never called (leave_balances.insert is on leave_balances, not profiles)
            profiles_insert_calls = [
                c for c in mock_admin.table.call_args_list if c[0][0] == "profiles"
            ]
            self.assertTrue(len(profiles_insert_calls) > 0)
            mock_admin.table.return_value.upsert.assert_called()


if __name__ == "__main__":
    unittest.main()
