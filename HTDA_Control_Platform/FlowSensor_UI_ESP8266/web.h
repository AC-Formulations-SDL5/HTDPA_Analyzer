#pragma once
#include <WebServer.h>
#include "sensors.h"

static WebServer _server(80);

// Provided by the .ino
extern void get_ui_snapshot(
  float s_flow_1s[NUM_SENSORS], float s_temp_1s[NUM_SENSORS],
  float s_mean10[NUM_SENSORS], float s_rms10[NUM_SENSORS], float s_cv10[NUM_SENSORS],
  bool s_ok_out[NUM_SENSORS],
  bool& is_recording, bool& is_csv_ready
);
extern void get_ofi_snapshot(
  float qplus[NUM_SENSORS], float qminus[NUM_SENSORS], float aflow[NUM_SENSORS], float cvflow[NUM_SENSORS],
  float tmean10[NUM_SENSORS], float tsd10[NUM_SENSORS], float tcv10[NUM_SENSORS]
);
extern void get_log_status(long& csv_bytes, float& elapsed_s, float& seconds_to_next, int& record_interval_s);
extern String get_log_filename();
extern bool start_run();
extern void stop_run();
extern bool stream_csv_to_client(WebServer& server);

// ── Pump state (RMSP V6 one-switch: RX home ↔ soft far end) ─
// Motion runs on the Mac worker; ESP only stores shared settings / run state.
enum PumpState { PUMP_IDLE = 0, PUMP_RUNNING = 1, PUMP_STOPPING = 2 };
static PumpState pump_state         = PUMP_IDLE;
static float     pump_rpm           = 30.0f;   // cruise RPM toward RX
static float     pump_distance_mm   = 37.0f;   // stroke from RX (max 48 mm)
static float     pump_approach_rpm  = 5.0f;
static float     pump_slow_zone_mm  = 5.0f;    // RX switch-accept window (mm)
static float     pump_startup_search_mm = 5.0f;
static float     pump_home_overrun_mm   = 0.25f;
static float     pump_acceleration  = 0.5f;    // rev/s^2 (V6 GUI default)
static float     pump_deceleration  = 0.5f;
static bool      pump_use_tic_ramps = false;
static bool      pump_cruise_only  = false;
static float     pump_sleep_bottom_s = 1.5f;  // dwell after RX home, before far-end stroke
static float     pump_sleep_top_s    = 1.5f;  // dwell after far end, before next home
static int       pump_num_cycles    = 1;
static bool      pump_run_forever   = false;
static int       pump_current_cycle = 0;
// OFI stroke telemetry — reported by the Python pump controller each cycle
static String    pump_direction     = "-";   // "UP" / "DOWN" / "-"
static float     pump_fs            = 0.0f;  // stroke frequency, strokes/min
static float     pump_duty_pct      = 0.0f;  // % of cycle time spent in the forward (up) stroke
static float     pump_cycle_time_s  = 0.0f;  // duration of the last full cycle, seconds
static String    pump_start_at     = "raised"; // "bottom" = already on RX; "raised" homes first
static String    pump_last_error   = "";
static bool      pump_tx_active    = false;  // field name kept for API compat; value is RX home
static float     pump_position_mm  = 0.0f;
static bool      pump_setup_ok     = false;

// HTTP Handlers
static void _handle_root() {
  _server.send(200, "text/plain",
    "HTDA flow API online.\n"
    "Open the dashboard on the lab PC:\n"
    "  http://localhost:8765\n"
    "Endpoints: /api /api/pump /start /stop /log.csv\n");
}

static void _handle_api(){
  float f_1s[NUM_SENSORS], t_1s[NUM_SENSORS];
  float m[NUM_SENSORS], r[NUM_SENSORS], cv[NUM_SENSORS];
  bool ok[NUM_SENSORS];
  bool rec, csv;

  get_ui_snapshot(f_1s, t_1s, m, r, cv, ok, rec, csv);

  float qplus[NUM_SENSORS], qminus[NUM_SENSORS], aflow[NUM_SENSORS], cvflow[NUM_SENSORS];
  float tmean10[NUM_SENSORS], tsd10[NUM_SENSORS], tcv10[NUM_SENSORS];
  get_ofi_snapshot(qplus, qminus, aflow, cvflow, tmean10, tsd10, tcv10);

  long csvBytes; float elapsedS, nextRecS; int recIntervalS;
  get_log_status(csvBytes, elapsedS, nextRecS, recIntervalS);

  String j = "{";
  for (int i = 0; i < NUM_SENSORS; i++) {
    j += "\"s" + String(i+1) + "\":{";
    j += "\"flow_1s\":" + String(f_1s[i],3) + ",\"temp_1s\":" + String(t_1s[i],3) + ",";
    j += "\"mean10\":" + String(m[i],3) + ",\"rms10\":" + String(r[i],3) + ",\"cv10\":" + String(cv[i],2) + ",";
    j += "\"qplus\":" + String(qplus[i],2) + ",\"qminus\":" + String(qminus[i],2) + ",";
    j += "\"aflow\":" + String(aflow[i],2) + ",\"cvflow\":" + String(cvflow[i],2) + ",";
    j += "\"temp_mean10\":" + String(tmean10[i],2) + ",\"temp_sd10\":" + String(tsd10[i],3) + ",\"temp_cv10\":" + String(tcv10[i],2) + ",";
    j += "\"ok\":" + String(ok[i] ? "true" : "false") + ",";
    j += "\"enabled\":" + String(get_sensor_enabled((uint8_t)(i + 1)) ? "true" : "false") + ",";
    j += "\"k\":" + String(get_sensor_k((uint8_t)(i + 1)), 3);
    j += "}";
    if (i < NUM_SENSORS - 1) j += ",";
  }
  j += ",\"run\":{";
  j += "\"recording\":" + String(rec ? "true" : "false") + ",\"csv_ready\":" + String(csv ? "true" : "false") + ",";
  j += "\"csv_size_bytes\":" + String(csvBytes) + ",\"elapsed_s\":" + String(elapsedS,1) + ",";
  j += "\"seconds_to_next_record\":" + String(nextRecS,1) + ",\"record_interval_s\":" + String(recIntervalS) + ",";
  j += "\"file_name\":\"" + get_log_filename() + "\"";
  j += "}}";
  _server.send(200, "application/json", j);
}

static void _handle_start(){
  if (start_run()) {
    _server.send(200, "text/plain", "started");
  } else {
    _server.send(500, "text/plain", "Unable to start recording. Check the microSD card.");
  }
}
static void _handle_run() {
  if (pump_state != PUMP_IDLE) { _server.send(409, "text/plain", "busy"); return; }
  if (!start_run()) {
    _server.send(500, "text/plain", "Unable to start recording. Check the microSD card.");
    return;
  }
  pump_current_cycle = 0;
  pump_direction     = "-";
  pump_fs            = 0.0f;
  pump_duty_pct      = 0.0f;
  pump_cycle_time_s  = 0.0f;
  pump_state = PUMP_RUNNING;
  Serial.println("[pump] RUNNING");
  _server.send(200, "text/plain", "running");
}

static void _handle_stop() {
  if (pump_state == PUMP_RUNNING) {
    pump_state = PUMP_STOPPING;
    Serial.println("[pump] STOPPING");
  }
  if (pump_state == PUMP_IDLE) stop_run();
  _server.send(200, "text/plain", pump_state == PUMP_IDLE ? "stopped" : "stopping");
}

static void _handle_log(){
  if (!stream_csv_to_client(_server)) {
    _server.send(404, "text/plain", "No CSV found. Start a run first.");
  }
}

static void _handle_logo(){
  File f = LittleFS.open("/logo.png", "r");
  if (f) {
    _server.streamFile(f, "image/png");
    f.close();
  } else {
    _server.send(404, "text/plain", "Logo not found");
  }
}

static void _handle_upload() {
  HTTPUpload& upload = _server.upload();
  static File uploadFile;

  if (upload.status == UPLOAD_FILE_START) {
    String filename = upload.filename;
    if (!filename.endsWith(".png")) {
      return;
    }
    if (LittleFS.exists("/logo.png")) {
      LittleFS.remove("/logo.png");
    }
    uploadFile = LittleFS.open("/logo.png", "w");
    if (!uploadFile) {
      Serial.println("Failed to create logo file");
    }
  } else if (upload.status == UPLOAD_FILE_WRITE) {
    if (uploadFile && upload.currentSize > 0) {
      uploadFile.write(upload.buf, upload.currentSize);
    }
  } else if (upload.status == UPLOAD_FILE_END) {
    if (uploadFile) {
      uploadFile.close();
      Serial.println("Logo upload completed: " + String(upload.totalSize) + " bytes");
    }
  } else if (upload.status == UPLOAD_FILE_ABORTED) {
    if (uploadFile) {
      uploadFile.close();
      if (LittleFS.exists("/logo.png")) {
        LittleFS.remove("/logo.png");
      }
    }
  }
}

static void _handle_upload_response() {
  _server.sendHeader("Location", "/");
  _server.send(303, "text/plain", "Upload complete. Redirecting...");
}

// ── Pump HTTP handlers ────────────────────────────────────
static String _json_escape(const String& raw) {
  String out;
  out.reserve(raw.length() + 8);
  for (size_t i = 0; i < raw.length(); i++) {
    char c = raw[i];
    if (c == '\\' || c == '"') { out += '\\'; out += c; }
    else if (c == '\n') out += "\\n";
    else if (c == '\r') out += "\\r";
    else if (c == '\t') out += "\\t";
    else out += c;
  }
  return out;
}

static void _handle_pump_api() {
  const char* st = pump_state == PUMP_IDLE    ? "IDLE"
                 : pump_state == PUMP_RUNNING  ? "RUNNING"
                 :                              "STOPPING";
  String j = "{\"state\":\""; j += st; j += "\",";
  j += "\"rpm\":"          + String(pump_rpm, 1)                              + ",";
  j += "\"distance_mm\":"  + String(pump_distance_mm, 1)                     + ",";
  j += "\"approach_rpm\":" + String(pump_approach_rpm, 1)                    + ",";
  j += "\"slow_zone_mm\":" + String(pump_slow_zone_mm, 2)                    + ",";
  j += "\"startup_search_mm\":" + String(pump_startup_search_mm, 2)          + ",";
  j += "\"home_overrun_mm\":" + String(pump_home_overrun_mm, 2)              + ",";
  j += "\"acceleration\":" + String(pump_acceleration, 3)                    + ",";
  j += "\"deceleration\":" + String(pump_deceleration, 3)                    + ",";
  j += "\"use_tic_ramps\":" + String(pump_use_tic_ramps ? "true" : "false")  + ",";
  j += "\"cruise_only\":" + String(pump_cruise_only ? "true" : "false")      + ",";
  j += "\"sleep_bottom_s\":" + String(pump_sleep_bottom_s, 2)                 + ",";
  j += "\"sleep_top_s\":"  + String(pump_sleep_top_s, 2)                     + ",";
  j += "\"num_cycles\":"   + String(pump_num_cycles)                         + ",";
  j += "\"run_forever\":"  + String(pump_run_forever ? "true" : "false")     + ",";
  j += "\"current_cycle\":" + String(pump_current_cycle)                     + ",";
  j += "\"direction\":\"" + pump_direction + "\",";
  j += "\"start_at\":\"" + pump_start_at + "\",";
  j += "\"fs\":"           + String(pump_fs, 2)                              + ",";
  j += "\"duty_pct\":"     + String(pump_duty_pct, 1)                        + ",";
  j += "\"cycle_time_s\":" + String(pump_cycle_time_s, 2)                    + ",";
  j += "\"tx_active\":"    + String(pump_tx_active ? "true" : "false")       + ",";
  j += "\"position_mm\":"  + String(pump_position_mm, 3)                     + ",";
  j += "\"setup_ok\":"     + String(pump_setup_ok ? "true" : "false")        + ",";
  j += "\"last_error\":\"" + _json_escape(pump_last_error) + "\"";
  j += "}";
  _server.send(200, "application/json", j);
}

static String _normalize_start_at(String v) {
  v.toLowerCase();
  v.trim();
  if (v == "bottom" || v == "down" || v == "limit" || v == "home" || v == "tx" || v == "rx") return String("bottom");
  return String("raised");
}

static float _clamp_sleep_s(float v) {
  if (v < 0.0f)   return 0.0f;
  if (v > 300.0f) return 300.0f;
  return v;
}

static float _clamp_stroke_mm(float v) {
  if (v < 0.0025f) return 0.0025f;
  if (v > 48.0f)   return 48.0f;
  return v;
}

static float _clamp_rpm(float v) {
  if (v < 0.1f)  return 0.1f;
  if (v > 80.0f) return 80.0f;
  return v;
}

static float _clamp_mm_param(float v, float lo, float hi) {
  if (v < lo) return lo;
  if (v > hi) return hi;
  return v;
}

static void _handle_pump_settings() {
  // Motion params and dwells can be updated at any time (Python applies at next endpoint).
  // Cycle count and run-forever are locked once a run starts.
  if (_server.hasArg("rpm"))
    pump_rpm = _clamp_rpm(_server.arg("rpm").toFloat());
  if (_server.hasArg("distance_mm"))
    pump_distance_mm = _clamp_stroke_mm(_server.arg("distance_mm").toFloat());
  if (_server.hasArg("approach_rpm"))
    pump_approach_rpm = _clamp_rpm(_server.arg("approach_rpm").toFloat());
  if (_server.hasArg("slow_zone_mm"))
    pump_slow_zone_mm = _clamp_mm_param(_server.arg("slow_zone_mm").toFloat(), 0.0025f, 48.0f);
  if (_server.hasArg("startup_search_mm"))
    pump_startup_search_mm = _clamp_mm_param(_server.arg("startup_search_mm").toFloat(), 0.0025f, 48.0f);
  if (_server.hasArg("home_overrun_mm"))
    pump_home_overrun_mm = _clamp_mm_param(_server.arg("home_overrun_mm").toFloat(), 0.0f, pump_slow_zone_mm);
  if (_server.hasArg("acceleration"))
    pump_acceleration = _clamp_mm_param(_server.arg("acceleration").toFloat(), 0.01f, 50.0f);
  if (_server.hasArg("deceleration"))
    pump_deceleration = _clamp_mm_param(_server.arg("deceleration").toFloat(), 0.01f, 50.0f);
  if (_server.hasArg("use_tic_ramps"))
    pump_use_tic_ramps = _server.arg("use_tic_ramps") == "1" || _server.arg("use_tic_ramps") == "true";
  if (_server.hasArg("cruise_only"))
    pump_cruise_only = _server.arg("cruise_only") == "1" || _server.arg("cruise_only") == "true";
  if (_server.hasArg("sleep_bottom_s"))
    pump_sleep_bottom_s = _clamp_sleep_s(_server.arg("sleep_bottom_s").toFloat());
  if (_server.hasArg("sleep_top_s"))
    pump_sleep_top_s = _clamp_sleep_s(_server.arg("sleep_top_s").toFloat());
  if (_server.hasArg("start_at"))
    pump_start_at = _normalize_start_at(_server.arg("start_at"));
  if (pump_state == PUMP_IDLE) {
    if (_server.hasArg("num_cycles"))  pump_num_cycles  = _server.arg("num_cycles").toInt();
    if (_server.hasArg("run_forever")) pump_run_forever = _server.arg("run_forever") == "1";
  }
  _server.send(200, "text/plain", "ok");
}

static void _handle_pump_run() {
  if (pump_state != PUMP_IDLE) { _server.send(409, "text/plain", "busy"); return; }
  pump_current_cycle = 0;
  pump_direction     = "-";
  pump_fs            = 0.0f;
  pump_duty_pct      = 0.0f;
  pump_cycle_time_s  = 0.0f;
  pump_last_error    = "";
  pump_setup_ok      = false;
  pump_state = PUMP_RUNNING;
  Serial.println("[pump] RUNNING");
  _server.send(200, "text/plain", "running");
}

static void _handle_pump_stop() {
  if (pump_state == PUMP_RUNNING) { pump_state = PUMP_STOPPING; Serial.println("[pump] STOPPING"); }
  _server.send(200, "text/plain", "stopping");
}

static void _handle_pump_idle() {
  if (_server.hasArg("completed_cycles")) pump_current_cycle = _server.arg("completed_cycles").toInt();
  pump_state     = PUMP_IDLE;
  pump_direction = "-";
  stop_run();
  Serial.println("[pump] IDLE");
  _server.send(200, "text/plain", "idle");
}

static void _handle_pump_cycle() {
  if (_server.hasArg("current_cycle")) pump_current_cycle = _server.arg("current_cycle").toInt();
  if (_server.hasArg("fs"))            pump_fs            = _server.arg("fs").toFloat();
  if (_server.hasArg("duty_pct"))      pump_duty_pct      = _server.arg("duty_pct").toFloat();
  if (_server.hasArg("cycle_time_s"))  pump_cycle_time_s  = _server.arg("cycle_time_s").toFloat();
  _server.send(200, "text/plain", "ok");
}

static void _handle_pump_phase() {
  if (_server.hasArg("direction")) pump_direction = _server.arg("direction");
  _server.send(200, "text/plain", "ok");
}

static void _handle_pump_fault() {
  // Worker publishes faults / live TX / position for every browser.
  if (_server.hasArg("last_error")) pump_last_error = _server.arg("last_error");
  if (_server.hasArg("clear") && _server.arg("clear") == "1") pump_last_error = "";
  if (_server.hasArg("tx_active"))
    pump_tx_active = _server.arg("tx_active") == "1" || _server.arg("tx_active") == "true";
  if (_server.hasArg("position_mm")) pump_position_mm = _server.arg("position_mm").toFloat();
  if (_server.hasArg("setup_ok"))
    pump_setup_ok = _server.arg("setup_ok") == "1" || _server.arg("setup_ok") == "true";
  _server.send(200, "text/plain", "ok");
}

// ── Sensor calibration handler ─────────────────────────────
static void _handle_sensor_calib() {
  if (_server.hasArg("k1")) set_sensor_k(1, _server.arg("k1").toFloat());
  if (_server.hasArg("k2")) set_sensor_k(2, _server.arg("k2").toFloat());
  if (_server.hasArg("k3")) set_sensor_k(3, _server.arg("k3").toFloat());
  if (_server.hasArg("k4")) set_sensor_k(4, _server.arg("k4").toFloat());
  _server.send(200, "text/plain", "ok");
}

inline void web_begin() {
  _server.on("/", HTTP_GET, _handle_root);
  _server.on("/api", HTTP_GET, _handle_api);
  _server.on("/run", HTTP_POST, _handle_run);
  _server.on("/start", HTTP_POST, _handle_start);
  _server.on("/stop",  HTTP_POST, _handle_stop);
  _server.on("/log.csv", HTTP_GET, _handle_log);
  _server.on("/logo.png", HTTP_GET, _handle_logo);
  _server.on("/upload",        HTTP_POST, _handle_upload_response, _handle_upload);
  _server.on("/api/pump",      HTTP_GET,  _handle_pump_api);
  _server.on("/pump/settings", HTTP_POST, _handle_pump_settings);
  _server.on("/pump/run",      HTTP_POST, _handle_pump_run);
  _server.on("/pump/stop",     HTTP_POST, _handle_pump_stop);
  _server.on("/pump/idle",     HTTP_POST, _handle_pump_idle);
  _server.on("/pump/cycle",    HTTP_POST, _handle_pump_cycle);
  _server.on("/pump/phase",    HTTP_POST, _handle_pump_phase);
  _server.on("/pump/fault",    HTTP_POST, _handle_pump_fault);
  _server.on("/sensor/calib",  HTTP_POST, _handle_sensor_calib);
  _server.onNotFound([]{ _server.send(404, "text/plain", "Not found"); });
  _server.begin();
  Serial.println("[http] Server started on :80");
}

inline void web_loop() { _server.handleClient(); }
