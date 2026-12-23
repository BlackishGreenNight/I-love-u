"""Offline checks. No hardware, login, model, or network access required."""

import contextlib
import io
import json
import struct
import subprocess
import unittest
from unittest.mock import call, patch

import mi_tv as tv


def ack(number):
    return struct.pack("!BHBIH", 4, 7, 2, number, 0)


class RemoteTests(unittest.TestCase):
    def test_frames_hold_the_right_key_and_action(self):
        for action in (0, 1):
            frame = tv.key_frame(243, action)
            self.assertEqual(struct.unpack("!BHBIH", frame[:10]),
                             (4, len(frame) - 3, 1, 1 + action, len(frame) - 10))
            self.assertEqual(frame[15:25], struct.pack("!BiBi", 2, action, 3, 243))

    def test_out_of_order_acks(self):
        tv.read_acks(io.BytesIO(ack(2) + ack(1)))

    def test_duplicates_unknown_or_truncated_replies(self):
        for data in (ack(1) * 2, ack(3) + ack(1), ack(1) + ack(2)[:-1], b""):
            with self.subTest(data=data), self.assertRaises(ValueError):
                tv.read_acks(io.BytesIO(data))

    @patch("mi_tv.time.sleep")
    @patch("mi_tv.socket.create_connection")
    def test_press_and_release(self, connect, sleep):
        sock = connect.return_value.__enter__.return_value
        sock.makefile.return_value.__enter__.return_value = io.BytesIO(ack(1) + ack(2))
        tv.send_milink_key("tv.example", 244)
        self.assertEqual(sock.sendall.call_args_list,
                         [call(tv.key_frame(244, 0)), call(tv.key_frame(244, 1))])

    @patch("mi_tv.http.client.HTTPConnection")
    def test_only_explicit_success_counts(self, http):
        conn = http.return_value
        response = conn.getresponse.return_value
        response.status = 200
        for data in [b"[]", b"no", b"{}", b'{"status":1}', b'{"status":false}', b"x"*8193]:
            response.read.return_value = data
            with self.subTest(data=data[:16]), self.assertRaises(ValueError):
                tv.check_remote("tv.example")
            conn.close.assert_called()
        response.read.return_value = b'{"status":0}'
        self.assertEqual(tv.check_remote("tv.example"), ("responding", True))
        conn.request.assert_called_with("GET", "/request?action=isalive")
        response.status = 404
        with self.assertRaises(ValueError):
            tv.check_remote("tv.example")


class DisplayTests(unittest.TestCase):
    @patch("mi_tv.display_asleep")
    @patch("mi_tv.subprocess.check_output")
    def test_mac_detection(self, report, sleep):
        display = {"_name": "Mi TV", "spdisplays_online": "spdisplays_yes",
                   "_spdisplays_displayID": "5", "_spdisplays_pixels": "3840 x 2160"}
        report.return_value = json.dumps({"SPDisplaysDataType": [{"spdisplays_ndrvs": [display]}]})
        self.assertEqual(tv.mac_display("Other"), ("not detected", False))
        sleep.return_value = True
        self.assertEqual(tv.mac_display("Mi TV"), ("3840 x 2160, asleep", False))
        sleep.assert_called_once_with(5)
        sleep.return_value = False
        self.assertEqual(tv.mac_display("Mi TV"), ("3840 x 2160, awake", True))

    @patch("mi_tv.display_asleep")
    @patch("mi_tv.subprocess.check_output")
    def test_unknown_or_offline_display_never_queries_core_graphics(self, report, sleep):
        for display in [{"_name": "Mi TV"}, {"_name": "Mi TV", "spdisplays_online": "spdisplays_yes"}]:
            report.return_value = json.dumps({"SPDisplaysDataType": [{"spdisplays_ndrvs": [display]}]})
            self.assertFalse(tv.mac_display("Mi TV")[1])
        sleep.assert_not_called()

    @patch("mi_tv.check_milink", return_value=("reachable", True))
    @patch("mi_tv.check_remote", side_effect=TimeoutError("timeout"))
    @patch("mi_tv.mac_display", side_effect=FileNotFoundError("no profiler"))
    @patch("mi_tv.socket.gethostbyname", return_value="192.0.2.5")
    def test_failed_probes_do_not_hide_others(self, resolve, display, remote, milink):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = tv.main(["diagnose", "--json", "--host", "tv.example"])
        self.assertEqual(code, 1)
        result = json.loads(output.getvalue())
        self.assertFalse(result["display"]["ok"])
        self.assertFalse(result["remote"]["ok"])
        self.assertTrue(result["milink"]["ok"])
        self.assertNotIn("tv.example", output.getvalue())

    @patch("mi_tv.socket.gethostbyname", side_effect=OSError("unknown host"))
    @patch("mi_tv.mac_display", return_value=("awake", True))
    def test_unresolved_host_still_checks_mac(self, display, resolve):
        checks = tv.diagnose("tv.example", "Mi TV")
        self.assertTrue(checks["display"]["ok"])
        self.assertFalse(checks["remote"]["ok"])
        self.assertFalse(checks["milink"]["ok"])
        resolve.assert_called_once_with("tv.example")

    @patch.dict("os.environ", {}, clear=True)
    @patch("mi_tv.mac_display", return_value=("awake", True))
    @patch("mi_tv.socket.create_connection")
    @patch("mi_tv.http.client.HTTPConnection")
    def test_display_only_does_not_contact_tv(self, http, connect, display):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(tv.main(["diagnose", "--json"]), 0)
        self.assertEqual(list(json.loads(output.getvalue())), ["display"])
        http.assert_not_called()
        connect.assert_not_called()


class CommandTests(unittest.TestCase):
    @patch.dict("os.environ", {}, clear=True)
    @patch("mi_tv.socket.gethostbyname")
    def test_missing_host_or_unconfirmed_toggle(self, resolve):
        for args in [["hdmi1"], ["power-button", "--host", "tv.example"], ["wake", "--json"]]:
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as error:
                tv.main(args)
            self.assertEqual(error.exception.code, 2)
        resolve.assert_not_called()

    @patch.dict("os.environ", {"MI_TV_HOST": "tv.example"})
    @patch("mi_tv.socket.gethostbyname", return_value="192.0.2.5")
    @patch("mi_tv.remote")
    def test_explicit_button(self, remote, resolve):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(tv.main(["power-button", "--confirm-toggle"]), 0)
        resolve.assert_called_with("tv.example")
        remote.assert_called_once_with("192.0.2.5", "controller", action="keyevent", keycode="power")

    @patch("mi_tv.cec")
    def test_ambiguous_cec_connection_sends_nothing(self, cec):
        cec.return_value = {"connections": [{"id": 1}, {"id": 2}]}
        with self.assertRaises(ValueError):
            tv.cec_wake("helper")
        cec.assert_called_once_with("helper", "connections")

    @patch("mi_tv.time.sleep")
    @patch("mi_tv.subprocess.Popen")
    @patch("mi_tv.cec")
    def test_cec_waits_for_on_before_switch(self, cec, wake_mac, sleep):
        cec.side_effect = [
            {"connections": [{"id": 3}]}, {"acknowledged": True},
            subprocess.TimeoutExpired("powerStatus", 7), {"raw": [0, 144, 1]},
            {"raw": [0, 144, 0]}, {"acknowledged": True},
        ]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(tv.main(["cec-wake", "--cec-tool", "helper"]), 0)
        self.assertEqual(cec.call_args_list, [call("helper", "connections"), call("helper", "viewOn", 3)]
                         + 3 * [call("helper", "powerStatus", 3)] + [call("helper", "macInput", 3)])
        wake_mac.assert_called_once()

    @patch("mi_tv.time.sleep")
    @patch("mi_tv.time.monotonic", side_effect=[10, 11, 71])
    @patch("mi_tv.subprocess.Popen")
    @patch("mi_tv.cec")
    def test_standby_does_not_switch_inputs(self, cec, wake_mac, clock, sleep):
        cec.side_effect = [{"connections": [{"id": 2}]}, {"acknowledged": True}, {"raw": [0, 144, 1]}]
        with self.assertRaisesRegex(ValueError, "power-on report"):
            tv.cec_wake("helper")
        wake_mac.assert_not_called()
        self.assertEqual(cec.call_count, 3)


if __name__ == "__main__":
    unittest.main()
