#include <WiFi.h>
#include <ESPmDNS.h>
#include <FS.h>
#include <LittleFS.h>
#include <SD_MMC.h>
#include <stdlib.h>
#include "sensors.h"
#include "web.h"

// Global sensor enabled array
bool sensor_enabled[NUM_SENSORS] = { true, true, true, true };

// Per-channel calibration factor: Qcorrected = k * Qsensor (set via web UI settings)
float sensor_k[NUM_SENSORS] = { 1.0f, 1.0f, 1.0f, 1.0f };

// Wi-Fi
const char* WIFI_SSID = "YOUR_WIFI_SSID";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";  // set locally before flashing; never commit
const char* MDNS_HOST = "HTDA-Flow";

static void wifi_connect() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.printf("[wifi] Connecting to %s", WIFI_SSID);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print('.'); }
  Serial.println();
  Serial.printf("[wifi] Connected. IP: %s\n", WiFi.localIP().toString().c_str());
  if (MDNS.begin(MDNS_HOST)) Serial.printf("[mdns] http://%s.local\n", MDNS_HOST);
}

// Fast sampling 20 Hz
static const unsigned long SAMPLE_MS = 50;   // 20 Hz
static unsigned long last_sample_ms = 0;

// Data buffers for 4 sensors
// This is the maximum history retained for the OFI descriptors (Q+/Q-/P-P/Q ratio/CVsignal
// and the inline-temperature stability stats). The *actual* look-back window used for those
// computations is sized dynamically from the pump's real measured cycle time (see
// ofi_window_samples() below) — this constant is just the hard ceiling on how far back that
// can reach. 60 s comfortably covers even a slow-RPM/long-stroke cycle with margin to spare.
// The CSV logging cadence (RECORD_MS below) is independent of this: it only ever averages the
// most recent 1 s of samples out of this buffer for each row.
static const int N10 = 1200; // 60 s @ 20 Hz ceiling
static float s_flow_buf[NUM_SENSORS][N10] = {0};
static float s_temp_buf[NUM_SENSORS][N10] = {0};
static int   buf_idx = -1;
static int   buf_count = 0;

// Sensor status
static bool s_ok[NUM_SENSORS] = {false};

// CV guard thresholds
static const float CV_MEAN_EPS   = 0.02f;  // mL/min
static const float TEMP_MEAN_EPS = 1.0f;   // deg C
static const float STROKE_DEADBAND = 3.0f; // mL/min - ignore noise around the zero-crossing
static const int   MAX_STROKE_PEAKS = 24;

// ── OFI look-back window ────────────────────────────────────
// Sized from the pump's real, measured cycle time (pump_cycle_time_s, reported live by the
// Python pump controller via /pump/cycle — see web.h) instead of a fixed guess, so Q+/Q-/P-P/
// Q ratio/CVsignal stay valid across the pump's whole RPM/stroke-length range: a fixed 10 s
// window can be shorter than one real stroke cycle at low RPM / long stroke settings, which
// silently truncates Q+/Q- and zeroes out CVsignal (it needs >=2 complete stroke segments).
static const float OFI_WINDOW_CYCLES = 3.0f;  // look back ~3 full strokes for a stable CVsignal
static const int   OFI_WINDOW_MIN    = 200;   // 10 s floor, used until a real cycle time is known

// Recording 1.0 s to CSV
static bool recording = false;
static bool csv_ready = false;
static unsigned long run_start_ms = 0;
static unsigned long last_record_ms = 0;
static const unsigned long RECORD_MS = 1000;  // 1.0 s

// microSD logging (Freenove FNK0060 onboard microSD, 1-bit SDMMC mode)
static const int SD_MMC_CLK_PIN = 14;
static const int SD_MMC_CMD_PIN = 15;
static const int SD_MMC_D0_PIN  = 2;
static const unsigned long SD_FLUSH_MS = 5000; // flush at most every 5 s while recording
static bool   sd_ready       = false;
static File   log_file;
static String active_log_path;
static unsigned long last_flush_ms = 0;

// helpers 
static inline int wrap(int i) { return (i + N10) % N10; }

static void reset_buffers() {
  buf_idx = -1;
  buf_count = 0;
  for (int i = 0; i < NUM_SENSORS; i++) {
    s_ok[i] = false;
    for (int j = 0; j < N10; j++) {
      s_flow_buf[i][j] = 0;
      s_temp_buf[i][j] = 0;
    }
  }
}

static void push_sample(float f[NUM_SENSORS], float t[NUM_SENSORS], bool ok[NUM_SENSORS]) {
  int next = (buf_idx + 1) % N10;
  if (buf_count < N10) buf_count++;

  for (int i = 0; i < NUM_SENSORS; i++) {
    s_flow_buf[i][next] = f[i];
    s_temp_buf[i][next] = t[i];
    s_ok[i] = ok[i];
  }

  buf_idx = next;
}

static void sample_20hz() {
  unsigned long now = millis();
  if (now - last_sample_ms < SAMPLE_MS) return;
  last_sample_ms = now;

  float f[NUM_SENSORS], t[NUM_SENSORS];
  bool ok[NUM_SENSORS];

  // Read all 4 sensors
  for (int i = 0; i < NUM_SENSORS; i++) {
    FlowReading r = read_sensor(i + 1);
    
    // if a read fails, reuse previous value
    if (buf_idx >= 0 && !r.ok) {
      f[i] = s_flow_buf[i][buf_idx];
      t[i] = s_temp_buf[i][buf_idx];
    } else {
      f[i] = r.flow_ml_min;
      t[i] = r.temp_c;
    }
    ok[i] = r.ok;
  }

  push_sample(f, t, ok);
}

static void compute_1s_means(float f[NUM_SENSORS], float t[NUM_SENSORS]) {
  if (buf_count == 0) {
    for (int i = 0; i < NUM_SENSORS; i++) {
      f[i] = t[i] = 0;
    }
    return; 
  }
  int n = min(buf_count, 20); // 1 s @ 20 Hz
  for (int i = 0; i < NUM_SENSORS; i++) {
    double sf = 0, st = 0;
    for (int j = 0; j < n; j++) {
      int idx = wrap(buf_idx - j);
      sf += s_flow_buf[i][idx]; 
      st += s_temp_buf[i][idx];
    }
    f[i] = sf / n; 
    t[i] = st / n;
  }
}

// pump_cycle_time_s is defined in web.h (reported live by the Python pump controller via
// /pump/cycle after each completed stroke). Sizing the OFI look-back window from it — rather
// than a fixed guess — keeps Q+/Q-/P-P/Q ratio/CVsignal valid across the pump's whole
// RPM/stroke-length range. Looking back several cycles (not just one) also gives CVsignal a
// stable, multi-cycle statistic instead of being at the mercy of a single stroke.
static int ofi_window_samples() {
  int samples = OFI_WINDOW_MIN;
  if (pump_cycle_time_s > 0.0f) {
    int from_cycle = (int)ceil((OFI_WINDOW_CYCLES * pump_cycle_time_s * 1000.0f) / SAMPLE_MS);
    samples = max(samples, from_cycle);
  }
  return min(buf_count, min(samples, N10));
}

static void compute_10s_metrics(int n, float mean[NUM_SENSORS], float rms[NUM_SENSORS], float cv[NUM_SENSORS]) {
  if (n == 0) {
    for (int i = 0; i < NUM_SENSORS; i++) {
      mean[i] = rms[i] = cv[i] = 0;
    }
    return;
  }
  for (int i = 0; i < NUM_SENSORS; i++) {
    double sum = 0, sumsq = 0;
    for (int j = 0; j < n; j++) {
      int idx = wrap(buf_idx - j);
      double v = s_flow_buf[i][idx];
      sum += v;
      sumsq += v * v;
    }
    double m = sum / n;
    double r = sqrt(max(0.0, sumsq / n));

    if (m < CV_MEAN_EPS) cv[i] = 0.0;
    else                 cv[i] = 100.0 * sqrt(max(0.0, r*r - m*m)) / m;

    mean[i] = m;
    rms[i] = r;
  }
}

// ── OFI: temperature mean/SD/CV over the OFI window (per channel) ─────────
static void compute_10s_temp_stats(int n, float mean[NUM_SENSORS], float sd[NUM_SENSORS], float cv[NUM_SENSORS]) {
  if (n == 0) {
    for (int i = 0; i < NUM_SENSORS; i++) mean[i] = sd[i] = cv[i] = 0;
    return;
  }
  for (int i = 0; i < NUM_SENSORS; i++) {
    double sum = 0, sumsq = 0;
    for (int j = 0; j < n; j++) {
      int idx = wrap(buf_idx - j);
      double v = s_temp_buf[i][idx];
      sum += v;
      sumsq += v * v;
    }
    double m = sum / n;
    double variance = max(0.0, sumsq / n - m * m);
    double s = sqrt(variance);
    mean[i] = m;
    sd[i]   = s;
    cv[i]   = (m < TEMP_MEAN_EPS) ? 0.0f : (float)(100.0 * s / m);
  }
}

// ── OFI: forward/reverse peak flow (Q+/Q-) ──────────────────
// Q+ = mean of the upper 10% of the oscillatory flow signal, Q- = mean of the lower 10%
// (kept signed: Q- is typically negative during the reverse stroke).
static int _cmp_float(const void* a, const void* b) {
  float fa = *(const float*)a, fb = *(const float*)b;
  return (fa > fb) - (fa < fb);
}

static void compute_flow_extremes(int n, float qplus[NUM_SENSORS], float qminus[NUM_SENSORS]) {
  static float tmp[N10];
  if (n == 0) {
    for (int i = 0; i < NUM_SENSORS; i++) qplus[i] = qminus[i] = 0;
    return;
  }
  for (int s = 0; s < NUM_SENSORS; s++) {
    for (int j = 0; j < n; j++) {
      tmp[j] = s_flow_buf[s][wrap(buf_idx - j)];
    }
    qsort(tmp, n, sizeof(float), _cmp_float);
    int k = n / 10;
    if (k < 1) k = 1;
    double sumHi = 0, sumLo = 0;
    for (int j = 0; j < k; j++) {
      sumLo += tmp[j];           // smallest k samples (most negative)
      sumHi += tmp[n - 1 - j];   // largest k samples
    }
    qplus[s]  = (float)(sumHi / k);
    qminus[s] = (float)(sumLo / k);
  }
}

// ── OFI: CVflow — cycle-to-cycle reproducibility ────────────
// Segments the flow buffer at zero-crossings (with a small deadband to reject sensor
// noise) and takes the peak magnitude of each completed half-cycle as one "stroke"
// sample; CVflow is the coefficient of variation across those stroke peaks.
static void compute_stroke_cv(int n, float cvflow[NUM_SENSORS]) {
  for (int s = 0; s < NUM_SENSORS; s++) {
    if (n < 4) { cvflow[s] = 0; continue; }

    float peaks[MAX_STROKE_PEAKS];
    int   peakCount = 0;
    int   sign = 0;      // 0 = undetermined, 1 = positive half-cycle, -1 = negative
    float segPeak = 0;

    for (int j = 0; j < n; j++) {
      // chronological order, oldest sample first
      float v = s_flow_buf[s][wrap(buf_idx - (n - 1) + j)];
      if (fabs(v) < STROKE_DEADBAND) continue;
      int vs = (v > 0) ? 1 : -1;

      if (sign == 0) {
        sign = vs;
        segPeak = fabs(v);
      } else if (vs == sign) {
        if (fabs(v) > segPeak) segPeak = fabs(v);
      } else {
        if (peakCount < MAX_STROKE_PEAKS) peaks[peakCount++] = segPeak;
        sign = vs;
        segPeak = fabs(v);
      }
    }
    // the last, still in-progress segment is discarded — it may be incomplete

    if (peakCount < 2) { cvflow[s] = 0; continue; }

    double sum = 0, sumsq = 0;
    for (int j = 0; j < peakCount; j++) { sum += peaks[j]; sumsq += (double)peaks[j] * peaks[j]; }
    double m = sum / peakCount;
    double variance = max(0.0, sumsq / peakCount - m * m);
    double sd = sqrt(variance);
    cvflow[s] = (m < 0.5) ? 0.0f : (float)(100.0 * sd / m);
  }
}

// ── microSD card (Freenove FNK0060 onboard microSD, 1-bit SDMMC mode) ──────
static bool mount_sd_card() {
  if (sd_ready) return true;

  SD_MMC.setPins(SD_MMC_CLK_PIN, SD_MMC_CMD_PIN, SD_MMC_D0_PIN);

  if (!SD_MMC.begin("/sdcard", true /* 1-bit mode */, false /* don't format on fail */)) {
    Serial.println("[sd] Card mount failed.");
    return false;
  }
  if (SD_MMC.cardType() == CARD_NONE) {
    Serial.println("[sd] No microSD card detected.");
    SD_MMC.end();
    return false;
  }

  sd_ready = true;
  Serial.printf("[sd] Card mounted. Capacity: %llu MB\n", SD_MMC.cardSize() / (1024ULL * 1024ULL));
  return true;
}

// Next unused /HTDPA_NNNN.csv path on the card, so every run is preserved
// (matches the existing HTDPA_0001.csv, HTDPA_0002.csv, ... convention).
static String create_next_log_path() {
  char path[32];
  for (unsigned run = 1; run < 10000; run++) {
    snprintf(path, sizeof(path), "/HTDPA_%04u.csv", run);
    if (!SD_MMC.exists(path)) return String(path);
  }
  return String("/HTDPA_latest.csv"); // fallback if 9999 runs already exist
}

// Recording 1.0 s per row to microSD
bool start_run() {
  if (recording) return true;

  if (!mount_sd_card()) {
    Serial.println("[run] Cannot start: microSD is unavailable.");
    return false;
  }

  active_log_path = create_next_log_path();
  if (SD_MMC.exists(active_log_path)) SD_MMC.remove(active_log_path);

  log_file = SD_MMC.open(active_log_path, FILE_WRITE);
  if (!log_file) {
    Serial.println("[run] Unable to create the CSV file.");
    return false;
  }
  log_file.println("time_s,s1_flow_ml_min,s1_temp_c,s2_flow_ml_min,s2_temp_c,s3_flow_ml_min,s3_temp_c,s4_flow_ml_min,s4_temp_c");
  log_file.flush();

  // do NOT stop streaming; just reset CSV state
  csv_ready = false;
  recording = true;
  run_start_ms = millis();
  last_record_ms = 0;
  last_flush_ms = run_start_ms;
  Serial.printf("[run] START recording: %s\n", active_log_path.c_str());
  return true;
}

void stop_run() {
  if (!recording) return;
  recording = false;
  if (log_file) {
    log_file.flush();
    log_file.close();
  }
  csv_ready = sd_ready && active_log_path.length() > 0 && SD_MMC.exists(active_log_path);
  Serial.println("[run] STOP recording; CSV ready");
}

static void record_if_due() {
  if (!recording) return;
  unsigned long now = millis();
  if (now - last_record_ms < RECORD_MS) return;
  last_record_ms = now;

  // Calculate mean over 1-second interval (20 samples @ 20Hz)
  int n = min(buf_count, 20); // ~1.0 s @ 20 Hz
  if (n == 0) return;

  double f[NUM_SENSORS] = {0}, t[NUM_SENSORS] = {0};
  for (int i = 0; i < n; i++) {
    int idx = wrap(buf_idx - i);
    for (int s = 0; s < NUM_SENSORS; s++) {
      f[s] += s_flow_buf[s][idx];
      t[s] += s_temp_buf[s][idx];
    }
  }

  // Average the values
  for (int s = 0; s < NUM_SENSORS; s++) {
    f[s] /= n;
    t[s] /= n;
  }

  float t_s = (now - run_start_ms) / 1000.0f;

  if (!log_file) return;
  log_file.printf("%.3f,%.1f,%.1f,%.1f,%.1f,%.1f,%.1f,%.1f,%.1f\n",
                   t_s, f[0], t[0], f[1], t[1], f[2], t[2], f[3], t[3]);

  // Flush periodically rather than every row, to limit SD wear/latency;
  // at most SD_FLUSH_MS worth of rows would be lost on unexpected power loss.
  if (now - last_flush_ms >= SD_FLUSH_MS) {
    log_file.flush();
    last_flush_ms = now;
  }
}

// API snapshot for web.h 
void get_ui_snapshot(
  float s_flow_1s[NUM_SENSORS], float s_temp_1s[NUM_SENSORS], 
  float s_mean10[NUM_SENSORS], float s_rms10[NUM_SENSORS], float s_cv10[NUM_SENSORS], 
  bool s_ok_out[NUM_SENSORS],
  bool& is_recording, bool& is_csv_ready
) {
  compute_1s_means(s_flow_1s, s_temp_1s);
  compute_10s_metrics(ofi_window_samples(), s_mean10, s_rms10, s_cv10);
  for (int i = 0; i < NUM_SENSORS; i++) {
    s_ok_out[i] = s_ok[i];
  }
  is_recording = recording; is_csv_ready = csv_ready;
}

// OFI snapshot for web.h: Q+, Q-, Aflow, CVflow, and temperature mean/SD/CV over the OFI window
void get_ofi_snapshot(
  float qplus[NUM_SENSORS], float qminus[NUM_SENSORS], float aflow[NUM_SENSORS], float cvflow[NUM_SENSORS],
  float tmean10[NUM_SENSORS], float tsd10[NUM_SENSORS], float tcv10[NUM_SENSORS]
) {
  int n = ofi_window_samples();
  compute_flow_extremes(n, qplus, qminus);
  compute_stroke_cv(n, cvflow);
  compute_10s_temp_stats(n, tmean10, tsd10, tcv10);
  for (int i = 0; i < NUM_SENSORS; i++) {
    aflow[i] = (fabs(qplus[i]) + fabs(qminus[i])) / 2.0f;
  }
}

// Data-logging status for web.h: CSV file size and recording/next-save timers
void get_log_status(long& csv_bytes, float& elapsed_s, float& seconds_to_next, int& record_interval_s) {
  csv_bytes = 0;
  if (recording && log_file) {
    csv_bytes = log_file.size();
  } else if (csv_ready && sd_ready && active_log_path.length() > 0) {
    File f = SD_MMC.open(active_log_path, FILE_READ);
    if (f) { csv_bytes = f.size(); f.close(); }
  }
  record_interval_s = RECORD_MS / 1000;
  if (recording) {
    unsigned long now = millis();
    elapsed_s = (now - run_start_ms) / 1000.0f;
    float remain = (RECORD_MS - (float)(now - last_record_ms)) / 1000.0f;
    seconds_to_next = remain < 0 ? 0 : remain;
  } else {
    elapsed_s = 0;
    seconds_to_next = 0;
  }
}

// Current/last run's CSV file name (without the leading slash), for the dashboard's
// Data Logging card — file names are auto-numbered (HTDPA_0001.csv, ...) on the SD card.
String get_log_filename() {
  if (active_log_path.length() == 0) return String("");
  String name = active_log_path;
  if (name.startsWith("/")) name.remove(0, 1);
  return name;
}

bool stream_csv_to_client(WebServer& server) {
  if (recording || !csv_ready || !sd_ready || active_log_path.length() == 0) return false;

  File f = SD_MMC.open(active_log_path, FILE_READ);
  if (!f) return false;

  String download_name = active_log_path;
  if (download_name.startsWith("/")) download_name.remove(0, 1);

  server.sendHeader("Content-Disposition", "attachment; filename=\"" + download_name + "\"");
  server.sendHeader("Cache-Control", "no-store");
  server.streamFile(f, "text/csv");
  f.close();
  return true;
}

void setup() {
  Serial.begin(115200);
  Serial.println("\n[boot] ESP32-WROVER Flow Dashboard");

  wifi_connect();
  
  // Print prominent IP address for web access
  Serial.println("\n========================================");
  Serial.printf("Web Dashboard URL: http://%s\n", WiFi.localIP().toString().c_str());
  Serial.println("========================================\n");
  
  if (!LittleFS.begin()) { LittleFS.format(); LittleFS.begin(); } // used for the logo image only
  mount_sd_card(); // used for CSV run logging; also retried lazily from start_run()
  sensors_begin();
  sensors_start();
  web_begin();  // routes for UI and CSV
}

void loop() {
  sample_20hz();      // always sampling/streaming
  record_if_due();    // only when recording == true
  web_loop();
}
