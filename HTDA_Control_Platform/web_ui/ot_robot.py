"""HTTP client for an OT-2 robot server (port 31950).

Speaks the same JSON as the Opentrons App: health, protocol upload, run
create, play/pause/stop, and command pages. No formulation logic.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

COMMAND_PAGE_LENGTH = 100
MAX_COMMAND_PAGES = 4
LIVE_RUN_STATUSES = ("running", "paused", "finishing", "stop-requested")
TERMINAL_RUN_STATUSES = ("succeeded", "finished", "stopped", "failed")
_TERMINAL_COMMAND_STATUSES = ("succeeded", "failed")
# Analysis runs in the dashboard's background launch thread, so allow long protocols.
ANALYSIS_POLL_ATTEMPTS = 300
ANALYSIS_POLL_SLEEP_S = 1.0
ROBOT_PORT = 31950


class RobotError(Exception):
    pass


class CalibrationRequired(RobotError):
    pass


class SetupRequired(RobotError):
    pass


class NotConnected(RobotError):
    pass


def robot_base_url(host):
    text = (host or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    parsed = urllib.parse.urlparse(text)
    if parsed.port is None:
        text = text.rstrip("/") + ":" + str(ROBOT_PORT)
    return text.rstrip("/")


class RobotClient:
    def __init__(self, base_url, timeout=30):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def health(self):
        status, body = self._request("GET", "/health")
        if status != 200:
            raise RobotError("Robot health check returned " + str(status))
        return body

    def upload_protocol(self, filename, source, on_analyzing=None):
        boundary = "----htda" + uuid.uuid4().hex
        payload = source if isinstance(source, bytes) else source.encode("utf-8")
        preamble = (
            "--" + boundary + "\r\n"
            'Content-Disposition: form-data; name="files"; filename="' + filename + '"\r\n'
            "Content-Type: text/x-python\r\n\r\n"
        ).encode("utf-8")
        closing = ("\r\n--" + boundary + "--\r\n").encode("utf-8")
        status, body = self._request(
            "POST",
            "/protocols",
            data=preamble + payload + closing,
            headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
        )
        if status not in (200, 201):
            raise RobotError("Protocol upload failed (" + str(status) + ")")
        protocol_id = body.get("data", {}).get("id")
        if not protocol_id:
            raise RobotError("Robot did not return a protocol id")
        if on_analyzing is not None:
            on_analyzing()
        self._require_analysis(protocol_id, body.get("data") or {})
        return {"protocol_id": protocol_id}

    def create_run(self, protocol_id):
        status, body = self._request(
            "POST",
            "/runs",
            json_body={"data": {"protocolId": protocol_id}},
        )
        if status not in (200, 201):
            raise RobotError("Creating the run failed (" + str(status) + ")")
        run_id = body.get("data", {}).get("id")
        if not run_id:
            raise RobotError("Robot did not return a run id")
        return run_id

    def require_idle(self):
        """Block only on live runs; stop leftover idle/orphaned runs so reconnect works."""
        status, body = self._request("GET", "/runs?pageLength=100")
        runs = body.get("data")
        if status != 200 or not isinstance(runs, list):
            raise RobotError("Cannot verify that the robot is idle")
        for run in runs:
            run_status = run.get("status")
            if run_status in TERMINAL_RUN_STATUSES:
                continue
            run_id = run.get("id")
            if run_status in LIVE_RUN_STATUSES:
                raise RobotError("Finish or stop the existing robot run before launching another protocol")
            # Orphaned idle / unstarted runs after a failed play or App leftover.
            if not run_id:
                raise RobotError("Finish or stop the existing robot run before launching another protocol")
            try:
                self.stop(run_id)
            except RobotError as exc:
                raise RobotError(
                    "Finish or stop the existing robot run before launching another protocol"
                ) from exc

    def play(self, run_id):
        self.run_action(run_id, "play")

    def pause(self, run_id):
        self.run_action(run_id, "pause")

    def stop(self, run_id):
        self.run_action(run_id, "stop")

    def run_action(self, run_id, action_type):
        label = {"play": "Play", "pause": "Pause", "stop": "Stop"}.get(action_type, action_type)
        status, _body = self._request(
            "POST",
            "/runs/" + run_id + "/actions",
            json_body={"data": {"actionType": action_type}},
        )
        if status not in (200, 201):
            raise RobotError(label + " failed (" + str(status) + ")")

    def run_status(self, run_id, commands=None, page_cap=MAX_COMMAND_PAGES):
        status, run_body = self._request("GET", "/runs/" + run_id)
        if status != 200:
            raise RobotError("Run status failed (" + str(status) + ")")
        run_data = run_body.get("data") or {}
        known, total_length = self._fetch_command_pages(run_id, commands, page_cap)
        summary = summarize_commands(known)
        if total_length is not None:
            summary["commands_total"] = max(int(total_length), len(known))
        status = run_data.get("status")
        summary["run_id"] = run_id
        summary["status"] = status
        summary["active"] = status not in TERMINAL_RUN_STATUSES
        summary["commands"] = known
        return summary

    def _fetch_command_pages(self, run_id, commands, page_cap):
        known = list(commands or [])
        cursor = _command_cursor(known)
        total_length = None
        seen = set()
        pages = 0
        limit = MAX_COMMAND_PAGES if page_cap is None else page_cap
        while pages < limit:
            if cursor in seen:
                break
            seen.add(cursor)
            path = (
                "/runs/" + run_id + "/commands?cursor=" + str(cursor)
                + "&pageLength=" + str(COMMAND_PAGE_LENGTH)
            )
            commands_status, commands_body = self._request("GET", path)
            if commands_status != 200:
                raise RobotError("Run commands failed (" + str(commands_status) + ")")
            page = commands_body.get("data") or []
            meta = commands_body.get("meta") or {}
            if meta.get("totalLength") is not None:
                total_length = int(meta["totalLength"])
            if not page:
                break
            if _page_repeats_origin(known, page, cursor):
                break
            known[cursor:cursor + len(page)] = [dict(item) for item in page]
            pages += 1
            if len(page) < COMMAND_PAGE_LENGTH:
                break
            next_cursor = cursor + len(page)
            if next_cursor <= cursor:
                break
            if total_length is not None and next_cursor >= total_length:
                break
            cursor = next_cursor
        return known, total_length

    def _require_analysis(self, protocol_id, data):
        summaries = data.get("analysisSummaries") or data.get("analyses") or []
        if not summaries:
            return
        summary = summaries[0]
        if summary.get("status") in ("pending", "running") and summary.get("id"):
            summary = self._poll_analysis(protocol_id, summary["id"])
        if _analysis_failed(summary):
            details = summary.get("errors") or []
            message = "; ".join(
                item.get("detail") or item.get("errorType") or "analysis error"
                for item in details
            )
            raise RobotError(message or "Protocol analysis failed")

    def _poll_analysis(self, protocol_id, analysis_id):
        for _attempt in range(ANALYSIS_POLL_ATTEMPTS):
            status, body = self._request(
                "GET",
                "/protocols/" + protocol_id + "/analyses/" + analysis_id,
            )
            if status != 200:
                raise RobotError("Analysis check failed (" + str(status) + ")")
            summary = body.get("data") or {}
            if summary.get("status") not in ("pending", "running"):
                return summary
            time.sleep(ANALYSIS_POLL_SLEEP_S)
        raise RobotError(
            "Protocol analysis did not finish after "
            + str(int(ANALYSIS_POLL_ATTEMPTS * ANALYSIS_POLL_SLEEP_S))
            + " s"
        )

    def _request(self, method, path, json_body=None, data=None, headers=None):
        payload = data
        header_map = dict(headers or {})
        header_map.setdefault("Opentrons-Version", "2")
        if json_body is not None:
            payload = json.dumps(json_body).encode("utf-8")
            header_map["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base_url + path,
            data=payload,
            headers=header_map,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
                parsed = json.loads(raw.decode("utf-8") or "null") if raw else None
                return response.status, parsed or {}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            raise RobotError("Robot returned " + str(exc.code) + ": " + raw[:300]) from exc
        except urllib.error.URLError as exc:
            raise RobotError("Robot unreachable: " + str(exc.reason)) from exc


def procedure_index(procedure, summary):
    """Index of the current procedure step from comments the robot has issued."""
    if not procedure:
        return 0
    status = summary.get("status")
    if status in TERMINAL_RUN_STATUSES:
        return max(0, len(procedure) - 1)
    issued = summary.get("issued_comments") or []
    labels = [step.get("label") or "" for step in procedure]
    matched = 0
    cursor = 0
    # Walk the robot's comments in order and advance to the next step with the same
    # label. Comments that are not timeline steps (inspection pauses, notes) are
    # skipped instead of freezing progress at the first mismatch.
    for comment in issued:
        try:
            index = labels.index(comment, cursor)
        except ValueError:
            continue
        matched = index
        cursor = index + 1
    return matched


def summarize_commands(commands):
    """Parse run commands into comment progress. No gantry overlay."""
    command_list = list(commands or [])
    commands_total = len(command_list)
    commands_done = sum(1 for command in command_list if command.get("status") == "succeeded")
    issued_comments = []
    step_comment = None
    for command in command_list:
        status = command.get("status")
        if status not in ("succeeded", "running", "executed", None):
            continue
        params = command.get("params") or {}
        message = params.get("message") or ""
        ctype = command.get("commandType") or command.get("command_type") or ""
        if message and ctype in ("", "comment", "pause"):
            issued_comments.append(message)
            if status in ("running", "succeeded", "executed", None):
                step_comment = message
    return {
        "step_comment": step_comment,
        "issued_comments": issued_comments,
        "commands_done": commands_done,
        "commands_total": commands_total,
    }


def _analysis_failed(summary):
    if summary.get("status") in ("pending", "running"):
        return True
    result = summary.get("result")
    if result == "error" or summary.get("errors"):
        return True
    return False


def _command_cursor(commands):
    for index, command in enumerate(commands or []):
        if command.get("status") not in _TERMINAL_COMMAND_STATUSES:
            return index
    return len(commands or [])


def _command_key(command):
    if not command:
        return None
    if command.get("id"):
        return ("id", command["id"])
    params = command.get("params") or {}
    return (
        command.get("commandType") or command.get("command_type") or "",
        params.get("message") or "",
        params.get("wellName") or params.get("well_name") or "",
    )


def _page_repeats_origin(known, page, cursor):
    if cursor <= 0 or not known or not page:
        return False
    if _command_key(page[0]) != _command_key(known[0]):
        return False
    if cursor < len(known) and _command_key(page[0]) == _command_key(known[cursor]):
        return False
    return True
