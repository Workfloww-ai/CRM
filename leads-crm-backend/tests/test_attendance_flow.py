import unittest
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone, timedelta
from starlette.testclient import TestClient
from main import app
from services.whatsapp import normalize_phone

IST = timezone(timedelta(hours=5, minutes=30))
client = TestClient(app, raise_server_exceptions=False)


class TestAttendanceFlow(unittest.TestCase):

    def setUp(self):
        self.mock_user = {
            "id": "emp-uuid-1",
            "full_name": "Test Employee",
            "phone": "918527880288",
            "email": "test@workfloww.ai"
        }

    @patch("routers.attendance.get_admin_client")
    @patch("routers.attendance.send_whatsapp_message")
    def test_morning_hi_does_not_trigger_checkout(self, mock_wa_msg, mock_admin_client):
        """When an employee sends 'hi' or chat right after checking in in the morning, do not trigger checkout."""
        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db
        mock_db.rpc.return_value.execute.return_value.data = [self.mock_user]

        # Checked in 5 minutes ago
        recent_checkin = (datetime.now(IST) - timedelta(minutes=5)).isoformat()
        mock_db.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [{
            "id": "rec-1",
            "user_id": "emp-uuid-1",
            "date": datetime.now(IST).strftime("%Y-%m-%d"),
            "check_in_at": recent_checkin,
            "check_out_at": None,
            "notes": None
        }]

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "918527880288",
                            "text": {"body": "hi"},
                            "type": "text"
                        }]
                    }
                }]
            }]
        }

        res = client.post("/api/whatsapp-webhook", json=payload)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("status"), "info_checked_in")
        self.assertTrue(mock_wa_msg.called)
        self.assertIn("checked in today", mock_wa_msg.call_args[0][1])

    @patch("routers.attendance.get_admin_client")
    def test_emoji_reaction_is_ignored(self, mock_admin_client):
        """WhatsApp reactions (like clicking 👍) or pure emoji text should be ignored without triggering checkout."""
        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db
        mock_db.rpc.return_value.execute.return_value.data = [self.mock_user]

        mock_db.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [{
            "id": "rec-1",
            "user_id": "emp-uuid-1",
            "date": datetime.now(IST).strftime("%Y-%m-%d"),
            "check_in_at": "2026-11-19T09:30:00+05:30",
            "check_out_at": None,
        }]

        # 1. Native WhatsApp reaction event
        reaction_payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "918527880288",
                            "type": "reaction",
                            "reaction": {"message_id": "wamid-123", "emoji": "👍"}
                        }]
                    }
                }]
            }]
        }
        res1 = client.post("/api/whatsapp-webhook", json=reaction_payload)
        self.assertEqual(res1.status_code, 200)

        # 2. Text message with only an emoji
        emoji_payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "918527880288",
                            "text": {"body": "👍"},
                            "type": "text"
                        }]
                    }
                }]
            }]
        }
        res2 = client.post("/api/whatsapp-webhook", json=emoji_payload)
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.json().get("status"), "ack_ignored")

    @patch("routers.attendance.get_admin_client")
    @patch("routers.attendance.send_whatsapp_message")
    @patch("routers.attendance.send_location_request_message")
    def test_checked_in_user_typing_checkout_triggers_checkout(self, mock_loc_msg, mock_wa_msg, mock_admin_client):
        """When an employee has already checked in today, typing 'Check out' triggers the checkout flow."""
        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db
        mock_db.rpc.return_value.execute.return_value.data = [self.mock_user]

        mock_db.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [{
            "id": "rec-1",
            "user_id": "emp-uuid-1",
            "date": datetime.now(IST).strftime("%Y-%m-%d"),
            "check_in_at": "2026-11-17T10:00:00+05:30",
            "check_out_at": None,
            "notes": None
        }]

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "918527880288",
                            "text": {"body": "Check out"},
                            "type": "text"
                        }]
                    }
                }]
            }]
        }

        res = client.post("/api/whatsapp-webhook", json=payload)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("status"), "checkout_location_requested")

    @patch("routers.attendance.get_admin_client")
    @patch("routers.attendance.send_whatsapp_message")
    def test_unchecked_in_user_typing_checkout_is_blocked(self, mock_wa_msg, mock_admin_client):
        """When an employee has NOT checked in yet today, typing 'checkout' reminds them to check in first."""
        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db
        mock_db.rpc.return_value.execute.return_value.data = [self.mock_user]

        # No record exists for today
        mock_db.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "918527880288",
                            "text": {"body": "checkout"},
                            "type": "text"
                        }]
                    }
                }]
            }]
        }

        res = client.post("/api/whatsapp-webhook", json=payload)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("status"), "not_checked_in")
        sent_text = mock_wa_msg.call_args[0][1]
        self.assertIn("haven't checked in", sent_text)

    @patch("routers.attendance.get_admin_client")
    @patch("routers.attendance.send_whatsapp_message")
    @patch("routers.attendance.check_non_working_day")
    def test_off_day_checkin_is_blocked(self, mock_non_working, mock_wa_msg, mock_admin_client):
        """On Sundays, 2nd/4th Saturdays, or holidays, check-in is not permitted and friendly message is returned."""
        mock_non_working.return_value = "Sunday (Weekly Off)"
        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db
        mock_db.rpc.return_value.execute.return_value.data = [self.mock_user]

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "918527880288",
                            "text": {"body": "Check-In"},
                            "type": "text"
                        }]
                    }
                }]
            }]
        }

        res = client.post("/api/whatsapp-webhook", json=payload)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("status"), "off_day")
        sent_text = mock_wa_msg.call_args[0][1]
        self.assertIn("Weekly Off", sent_text)

    @patch("routers.attendance.get_admin_client")
    @patch("routers.attendance.send_whatsapp_message")
    @patch("routers.attendance.check_non_working_day", return_value=None)
    def test_duplicate_checkin_prevented(self, mock_non_working, mock_wa_msg, mock_admin_client):
        """When an employee has already checked in today, a second check-in does not re-prompt or overwrite."""
        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db
        mock_db.rpc.return_value.execute.return_value.data = [self.mock_user]

        mock_db.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [{
            "id": "rec-1",
            "user_id": "emp-uuid-1",
            "date": datetime.now(IST).strftime("%Y-%m-%d"),
            "check_in_at": "2026-11-25T09:12:00+05:30",
            "check_out_at": None,
            "location_verified": True
        }]

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "from": "918527880288",
                            "text": {"body": "Check-In"},
                            "type": "text"
                        }]
                    }
                }]
            }]
        }

        res = client.post("/api/whatsapp-webhook", json=payload)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("status"), "already_checked_in")
        sent_text = mock_wa_msg.call_args[0][1]
        self.assertIn("already checked in", sent_text)

    @patch("routers.attendance.get_admin_client")
    def test_duplicate_webhook_message_id_ignored(self, mock_admin_client):
        """Webhook duplicate/retries with the same message_id are instantly dropped in-memory."""
        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db
        mock_db.rpc.return_value.execute.return_value.data = [self.mock_user]

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "id": "wamid-test-unique-12345",
                            "from": "918527880288",
                            "text": {"body": "👍"},
                            "type": "text"
                        }]
                    }
                }]
            }]
        }

        # First request
        res1 = client.post("/api/whatsapp-webhook", json=payload)
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(res1.json().get("status"), "ack_ignored")

        # Second request with identical message_id -> instantly dropped
        res2 = client.post("/api/whatsapp-webhook", json=payload)
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.json().get("status"), "duplicate_ignored")

    @patch("routers.attendance.get_admin_client")
    @patch("routers.attendance.send_location_request_message")
    @patch("routers.attendance.check_non_working_day", return_value=None)
    def test_duplicate_checkout_prompt_prevented(self, mock_non_working, mock_loc_msg, mock_admin_client):
        """If user taps OUT or sends message repeatedly, only ONE checkout prompt is sent."""
        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db
        mock_db.rpc.return_value.execute.return_value.data = [self.mock_user]

        mock_db.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [{
            "id": "rec-1",
            "user_id": "emp-uuid-1",
            "date": datetime.now(IST).strftime("%Y-%m-%d"),
            "check_in_at": "2026-11-25T09:00:00+05:30",
            "check_out_at": None,
            "location_verified": True
        }]

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "id": "wamid-out-1",
                            "from": "919999988888",
                            "text": {"body": "OUT"},
                            "type": "text"
                        }]
                    }
                }]
            }]
        }

        # First checkout attempt -> prompt sent
        res1 = client.post("/api/whatsapp-webhook", json=payload)
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(res1.json().get("status"), "checkout_location_requested")
        self.assertEqual(mock_loc_msg.call_count, 1)

        # Immediate second checkout attempt with different message_id -> throttled, no duplicate prompt
        payload["entry"][0]["changes"][0]["value"]["messages"][0]["id"] = "wamid-out-2"
        res2 = client.post("/api/whatsapp-webhook", json=payload)
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.json().get("status"), "checkout_already_pending")
        # Location message must NOT have been called again!
        self.assertEqual(mock_loc_msg.call_count, 1)

    @patch("routers.attendance.check_non_working_day", return_value=None)
    @patch("routers.attendance.get_admin_client")
    @patch("routers.attendance.send_whatsapp_message")
    def test_on_leave_button_marks_leave_and_replies_okay_on_leave(self, mock_wa_msg, mock_admin_client, _mock_off_day):
        """Tapping the 'On Leave' button in WhatsApp records approved leave for calendar/dashboard and replies 'Okay ..., on leave'."""
        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db

        def rpc_side_effect(fn_name, params):
            m = MagicMock()
            if fn_name == "get_profile_by_phone":
                m.execute.return_value.data = [{
                    "id": "emp-leave-1",
                    "full_name": "Priya Sharma",
                    "phone": "919811122233",
                    "email": "priya@workfloww.ai",
                    "is_active": True,
                }]
            elif fn_name == "record_whatsapp_leave":
                m.execute.return_value.data = {
                    "status": "created",
                    "record": {
                        "id": "leave-1",
                        "user_id": "emp-leave-1",
                        "leave_type": "On Leave",
                        "status": "approved",
                    },
                }
            return m

        mock_db.rpc.side_effect = rpc_side_effect
        mock_db.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "id": "wamid-on-leave-1",
                            "from": "919811122233",
                            "type": "button",
                            "button": {"text": "On Leave", "payload": "btn_on_leave"},
                        }]
                    }
                }]
            }]
        }

        res = client.post("/api/whatsapp-webhook", json=payload)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("status"), "on_leave_recorded")
        self.assertTrue(mock_wa_msg.called)
        sent_text = mock_wa_msg.call_args[0][1].lower()
        self.assertIn("okay", sent_text)
        self.assertIn("on leave", sent_text)
        self.assertIn("calendar", sent_text)

        # Verify record_whatsapp_leave RPC was called with today's date
        leave_rpc_calls = [c for c in mock_db.rpc.call_args_list if c[0][0] == "record_whatsapp_leave"]
        self.assertEqual(len(leave_rpc_calls), 1)
        self.assertEqual(leave_rpc_calls[0][0][1]["p_user_id"], "emp-leave-1")

    @patch("routers.attendance.check_non_working_day", return_value=None)
    @patch("routers.attendance.get_admin_client")
    @patch("routers.attendance.send_whatsapp_message")
    def test_on_leave_button_duplicate_same_day(self, mock_wa_msg, mock_admin_client, _mock_off_day):
        """Tapping 'On Leave' when already on leave today returns already_on_leave."""
        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db

        def rpc_side_effect(fn_name, params):
            m = MagicMock()
            if fn_name == "get_profile_by_phone":
                m.execute.return_value.data = [{
                    "id": "emp-leave-2",
                    "full_name": "Rahul Verma",
                    "phone": "919811122244",
                    "email": "rahul@workfloww.ai",
                    "is_active": True,
                }]
            elif fn_name == "record_whatsapp_leave":
                m.execute.return_value.data = {
                    "status": "already_on_leave",
                    "record": {"id": "leave-2", "status": "approved"},
                }
            return m

        mock_db.rpc.side_effect = rpc_side_effect
        mock_db.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "id": "wamid-on-leave-dup-1",
                            "from": "919811122244",
                            "type": "interactive",
                            "interactive": {
                                "type": "button_reply",
                                "button_reply": {"id": "btn_on_leave", "title": "On Leave"},
                            },
                        }]
                    }
                }]
            }]
        }

        res = client.post("/api/whatsapp-webhook", json=payload)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("status"), "already_on_leave")
        self.assertTrue(mock_wa_msg.called)
        self.assertIn("already marked on leave", mock_wa_msg.call_args[0][1].lower())

    @patch("routers.attendance.check_non_working_day", return_value=None)
    @patch("routers.attendance.get_admin_client")
    @patch("routers.attendance.send_whatsapp_message")
    def test_on_leave_after_checkin_does_not_overwrite(self, mock_wa_msg, mock_admin_client, _mock_off_day):
        """Tapping 'On Leave' after already checking in today informs employee to contact HR."""
        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db
        mock_db.rpc.return_value.execute.return_value.data = [{
            "id": "emp-leave-3",
            "full_name": "Neha Gupta",
            "phone": "919811122255",
            "email": "neha@workfloww.ai",
            "is_active": True,
        }]
        mock_db.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [{
            "id": "rec-3",
            "user_id": "emp-leave-3",
            "date": datetime.now(IST).strftime("%Y-%m-%d"),
            "check_in_at": datetime.now(IST).isoformat(),
            "check_out_at": None,
        }]

        payload = {
            "object": "whatsapp_business_account",
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "id": "wamid-on-leave-after-in",
                            "from": "919811122255",
                            "type": "button",
                            "button": {"text": "On Leave"},
                        }]
                    }
                }]
            }]
        }

        res = client.post("/api/whatsapp-webhook", json=payload)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("status"), "already_checked_in")
        self.assertTrue(mock_wa_msg.called)
        self.assertIn("already checked in", mock_wa_msg.call_args[0][1].lower())

    @patch("routers.hrms.create_leave_request")
    @patch("routers.hrms.get_hrms_profile")
    @patch("routers.hrms.get_client_for_user")
    def test_apply_leave_more_than_two_days_allowed(self, mock_get_client, mock_get_prof, mock_create_leave):
        """Employees can post leave requests for more than 2 days without a monthly cap error."""
        from types import SimpleNamespace
        from auth.dependencies import get_current_user
        mock_get_client.return_value = MagicMock()
        mock_get_prof.return_value.data = {"role_level": 0, "hrms_role": "employee"}
        mock_create_leave.return_value.data = [{
            "id": "leave-5d",
            "days_count": 5,
            "status": "pending",
        }]

        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id="emp-uuid-1", email="test@workfloww.ai", role="authenticated", token="tok"
        )
        try:
            res = client.post("/hrms/leave/request", json={
                "leave_type": "Monthly",
                "start_date": "2026-12-01",
                "end_date": "2026-12-05",
                "reason": "Family trip",
            })
        finally:
            app.dependency_overrides.pop(get_current_user, None)

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("days_count"), 5)

    @patch("routers.hrms.get_company_holidays")
    @patch("routers.hrms.get_leave_requests")
    @patch("routers.hrms.get_client_for_user")
    def test_leave_summary_calculates_wfh_separately(self, mock_get_client, mock_get_leaves, mock_get_holidays):
        """WFH days are counted in wfh_this_month and excluded from taken_this_month / used_this_month."""
        from types import SimpleNamespace
        from auth.dependencies import get_current_user
        month_prefix = datetime.now(timezone.utc).strftime("%Y-%m")
        mock_db = MagicMock()
        mock_db.table.return_value.select.return_value.execute.return_value.data = []
        mock_get_client.return_value = mock_db
        mock_get_holidays.return_value.data = []
        mock_get_leaves.return_value.data = [
            {
                "id": "l-1",
                "status": "approved",
                "leave_type": "WFH",
                "start_date": f"{month_prefix}-05",
                "end_date": f"{month_prefix}-06",
                "days_count": 2,
            },
            {
                "id": "l-2",
                "status": "approved",
                "leave_type": "Casual",
                "start_date": f"{month_prefix}-10",
                "end_date": f"{month_prefix}-12",
                "days_count": 3,
            },
        ]

        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id="emp-uuid-1", email="test@workfloww.ai", role="authenticated", token="tok"
        )
        try:
            res = client.get("/hrms/leave/summary")
        finally:
            app.dependency_overrides.pop(get_current_user, None)

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body.get("taken_this_month"), 3.0)
        self.assertEqual(body.get("used_this_month"), 3.0)
        self.assertEqual(body.get("wfh_this_month"), 2.0)

    @patch("routers.hrms.get_hrms_profile")
    @patch("routers.hrms.get_reimbursements")
    @patch("routers.hrms.get_client_for_user")
    def test_reimbursement_approvals_only_shown_to_selected_approver(self, mock_get_client, mock_get_claims, mock_get_prof):
        """Pending claims with a specific target_manager are only shown to that approver, not other admins/managers."""
        from types import SimpleNamespace
        from auth.permissions import require_hrms_manager_or_admin
        mock_get_client.return_value = MagicMock()
        mock_get_claims.return_value.data = [
            {"id": "c-1", "user_id": "emp-1", "status": "pending", "target_manager": "Manish Chum"},
            {"id": "c-2", "user_id": "emp-2", "status": "pending", "target_manager": "Both"},
        ]
        # Logged-in user is another admin/manager (Monalika), NOT Manish Chum
        mock_get_prof.return_value.data = {
            "id": "mgr-monalika",
            "full_name": "Monalika Goel",
            "email": "monalika@workfloww.ai",
            "role_level": 2,
            "hrms_role": "admin",
        }

        app.dependency_overrides[require_hrms_manager_or_admin] = lambda: SimpleNamespace(
            id="mgr-monalika", email="monalika@workfloww.ai", role="authenticated", token="tok"
        )
        try:
            res = client.get("/hrms/reimbursements/approvals")
        finally:
            app.dependency_overrides.pop(require_hrms_manager_or_admin, None)

        self.assertEqual(res.status_code, 200)
        ids = [c["id"] for c in res.json()]
        self.assertEqual(ids, ["c-2"])

    @patch("routers.attendance.send_whatsapp_message")
    @patch("routers.attendance._claim_reminder", return_value=(True, None))
    @patch("routers.attendance._update_record", return_value=[{"id": "rec-new"}])
    def test_auto_checkout_skips_already_flagged_days(self, mock_upd, mock_claim, mock_wa_msg):
        """auto_checkout_open_records must not re-message past days already flagged as Missing Check-Out."""
        from routers.attendance import auto_checkout_open_records
        mock_db = MagicMock()
        mock_db.table.return_value.select.return_value.lt.return_value.not_.is_.return_value.is_.return_value.execute.return_value.data = [
            {"id": "rec-old", "user_id": "emp-1", "date": "2026-12-20", "check_in_at": "2026-12-20T09:30:00+05:30", "notes": "Missing Check-Out"},
            {"id": "rec-new", "user_id": "emp-2", "date": "2026-12-28", "check_in_at": "2026-12-28T09:30:00+05:30", "notes": None},
        ]
        mock_db.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value.data = {
            "full_name": "Ansh Gahoi",
            "phone": "919999900000",
            "is_active": True,
        }

        res = auto_checkout_open_records(client=mock_db)
        self.assertEqual(res["flagged_missing_checkout"], 1)
        self.assertEqual(mock_upd.call_count, 1)
        self.assertEqual(mock_wa_msg.call_count, 1)
        self.assertIn("2026-12-28", mock_wa_msg.call_args[0][1])

    @patch("routers.attendance.get_client_for_user")
    def test_my_history_includes_approved_leaves(self, mock_get_client):
        """GET /hrms/attendance/my-history merges approved leave_requests into attendance history."""
        from types import SimpleNamespace
        from auth.dependencies import get_current_user

        mock_db = MagicMock()
        mock_get_client.return_value = mock_db

        def table_side_effect(name):
            t = MagicMock()
            if name == "attendance_records":
                t.select.return_value.eq.return_value.order.return_value.limit.return_value.execute.return_value.data = [
                    {
                        "id": "rec-1",
                        "user_id": "emp-uuid-1",
                        "date": "2026-12-26",
                        "check_in_at": "2026-12-26T09:00:00+05:30",
                        "check_out_at": "2026-12-26T18:00:00+05:30",
                        "status": "checked_out",
                        "work_hours": 9.0,
                    }
                ]
            elif name == "leave_requests":
                t.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [
                    {
                        "id": "lv-1",
                        "user_id": "emp-uuid-1",
                        "leave_type": "On Leave",
                        "start_date": "2026-12-28",
                        "end_date": "2026-12-28",
                        "status": "approved",
                        "reason": "Marked On Leave via WhatsApp",
                    }
                ]
            return t

        mock_db.table.side_effect = table_side_effect
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id="emp-uuid-1", email="test@workfloww.ai", role="authenticated", token="tok"
        )
        try:
            res = client.get("/hrms/attendance/my-history")
        finally:
            app.dependency_overrides.pop(get_current_user, None)

        self.assertEqual(res.status_code, 200)
        rows = res.json()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["date"], "2026-12-28")
        self.assertEqual(rows[0]["status"], "on_leave")
        self.assertTrue(rows[0]["is_leave"])

    @patch("routers.attendance.get_admin_client")
    def test_manager_manual_correction_updates_record(self, mock_admin_client):
        """Managers can edit/regularize an employee's attendance record via /manual-correction."""
        from types import SimpleNamespace
        from auth.permissions import require_hrms_manager_or_admin

        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db
        mock_db.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = [
            {
                "id": "rec-miss-1",
                "user_id": "emp-uuid-1",
                "date": "2026-12-10",
                "check_in_at": "2026-12-10T10:19:00+05:30",
                "check_out_at": None,
                "status": "checked_in",
                "notes": "Missing Check-Out",
            }
        ]
        mock_db.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [
            {
                "id": "rec-miss-1",
                "status": "checked_out",
                "work_hours": 8.0,
                "notes": "Regularized on employee request",
            }
        ]

        app.dependency_overrides[require_hrms_manager_or_admin] = lambda: SimpleNamespace(
            id="mgr-1", email="mgr@workfloww.ai", role="authenticated", token="tok"
        )
        try:
            res = client.post("/hrms/attendance/manual-correction", json={
                "user_id": "emp-uuid-1",
                "date": "2026-12-10",
                "status": "checked_out",
                "check_in_at": "2026-12-10T10:19:00+05:30",
                "check_out_at": "2026-12-10T18:19:00+05:30",
                "notes": "Regularized on employee request",
            })
        finally:
            app.dependency_overrides.pop(require_hrms_manager_or_admin, None)

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "checked_out")
        self.assertEqual(res.json()["work_hours"], 8.0)

    def test_default_shift_930_with_30min_tolerance(self):
        """9:30 shift with 30 min tolerance marks <= 10:00 on-time and > 10:00 late."""
        from routers.attendance import is_checkin_late
        shift = {"start_time": "09:30:00", "end_time": "18:30:00", "grace_minutes": 30}
        on_time = datetime(2026, 12, 30, 10, 0, 0, tzinfo=IST)
        late = datetime(2026, 12, 30, 10, 1, 0, tzinfo=IST)
        self.assertFalse(is_checkin_late(shift, on_time))
        self.assertTrue(is_checkin_late(shift, late))

    @patch("routers.attendance.get_admin_client")
    def test_manual_correction_from_on_leave_updates_calendar_leave(self, mock_admin_client):
        """Editing an employee from on_leave to checked_out withdraws the single-day leave_requests row."""
        from types import SimpleNamespace
        from auth.permissions import require_hrms_manager_or_admin

        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db

        att_table = MagicMock()
        att_table.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []
        att_table.insert.return_value.execute.return_value.data = [
            {"id": "rec-new-1", "user_id": "emp-uuid-1", "date": "2026-12-30", "status": "checked_out"}
        ]

        leave_table = MagicMock()
        leave_table.select.return_value.eq.return_value.eq.return_value.lte.return_value.gte.return_value.execute.return_value.data = [
            {
                "id": "lv-single-1",
                "user_id": "emp-uuid-1",
                "leave_type": "On Leave",
                "start_date": "2026-12-30",
                "end_date": "2026-12-30",
                "days_count": 1.0,
                "status": "approved",
            }
        ]

        def table_side_effect(name):
            return leave_table if name == "leave_requests" else att_table

        mock_db.table.side_effect = table_side_effect

        app.dependency_overrides[require_hrms_manager_or_admin] = lambda: SimpleNamespace(
            id="mgr-1", email="mgr@workfloww.ai", role="authenticated", token="tok"
        )
        try:
            res = client.post("/hrms/attendance/manual-correction", json={
                "user_id": "emp-uuid-1",
                "date": "2026-12-30",
                "status": "checked_out",
                "check_in_at": "2026-12-30T09:30:00+05:30",
                "check_out_at": "2026-12-30T18:30:00+05:30",
                "notes": "Worked from office",
            })
        finally:
            app.dependency_overrides.pop(require_hrms_manager_or_admin, None)

        self.assertEqual(res.status_code, 200)
        leave_table.update.assert_called_once_with({"status": "withdrawn"})

    @patch("routers.hrms.get_admin_client")
    def test_manager_can_edit_and_delete_leave_request(self, mock_admin_client):
        """Managers can edit any employee's leave (recomputing days_count) or delete it."""
        from types import SimpleNamespace
        from auth.permissions import require_hrms_manager_or_admin

        mock_db = MagicMock()
        mock_admin_client.return_value = mock_db
        mock_db.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            {
                "id": "lv-edit-1",
                "user_id": "emp-uuid-1",
                "leave_type": "Monthly",
                "start_date": "2026-12-20",
                "end_date": "2026-12-20",
                "days_count": 1.0,
                "status": "approved",
            }
        ]
        mock_db.table.return_value.update.return_value.eq.return_value.execute.return_value.data = [
            {
                "id": "lv-edit-1",
                "leave_type": "WFH",
                "start_date": "2026-12-20",
                "end_date": "2026-12-22",
                "days_count": 3,
                "status": "approved",
            }
        ]

        app.dependency_overrides[require_hrms_manager_or_admin] = lambda: SimpleNamespace(
            id="mgr-1", email="mgr@workfloww.ai", role="authenticated", token="tok"
        )
        try:
            res_patch = client.patch("/hrms/leave/lv-edit-1", json={
                "leave_type": "WFH",
                "start_date": "2026-12-20",
                "end_date": "2026-12-22",
                "status": "approved",
            })
            res_del = client.delete("/hrms/leave/lv-edit-1")
        finally:
            app.dependency_overrides.pop(require_hrms_manager_or_admin, None)

        self.assertEqual(res_patch.status_code, 200)
        self.assertEqual(res_patch.json()["days_count"], 3)
        self.assertEqual(res_patch.json()["leave_type"], "WFH")
        self.assertEqual(res_del.status_code, 200)
        self.assertEqual(res_del.json()["status"], "deleted")


if __name__ == "__main__":
    unittest.main()

