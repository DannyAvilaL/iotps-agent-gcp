#include <SPI.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_GC9A01A.h>
#include <LiquidCrystal_I2C.h>
#include <Arduino_RouterBridge.h>

// --- Pines GC9A01A #1 (CPU) ---
#define CPU_CS   10
#define CPU_DC   9
#define CPU_RST  8

// --- Pines GC9A01A #2 (Estado del Agente) ---
#define ST_CS    7
#define ST_DC    6
#define ST_RST   5

// --- Controles físicos ---
#define BTN_ALERT 2   // Botón 1: Disparar alerta
#define BTN_HITL  3   // Botón 2: Aprobar acción (HITL)
#define POT_PIN   A0  // Potenciómetro: Simulación de CPU

Adafruit_GC9A01A tftCpu(CPU_CS, CPU_DC, CPU_RST);
Adafruit_GC9A01A tftState(ST_CS, ST_DC, ST_RST);
LiquidCrystal_I2C lcd(0x27, 16, 2); // Cambiar a 0x3F si no muestra texto

int lastCpu = -1;
unsigned long lastBtnTime = 0;
const unsigned long DEBOUNCE_MS = 350;

// --- Helpers de dibujo ---
void drawCpuGauge(int cpu) {
  uint16_t color = GC9A01A_GREEN;
  if (cpu <= 10) {
    color = GC9A01A_RED;
  } else if (cpu <= 45) {
    color = GC9A01A_YELLOW;
  }

  tftCpu.fillScreen(GC9A01A_BLACK);
  tftCpu.drawCircle(120, 120, 110, color);
  tftCpu.drawCircle(120, 120, 108, color);

  tftCpu.setTextColor(GC9A01A_WHITE);
  tftCpu.setTextSize(2);
  tftCpu.setCursor(60, 65);
  tftCpu.print("DISK Avail %");

  tftCpu.setTextColor(color);
  tftCpu.setTextSize(5);
  tftCpu.setCursor(cpu == 100 ? 60 : (cpu >= 10 ? 75 : 95), 105);
  tftCpu.print(cpu);
  tftCpu.print("%");
}

void drawAgentState(const String& state) {
  uint16_t color = GC9A01A_GREEN;
  if (state == "THINKING") {
    color = GC9A01A_YELLOW;
  } else if (state == "ALERT" || state == "ERROR") {
    color = GC9A01A_RED;
  } else if (state == "HITL") {
    color = GC9A01A_CYAN;
  }

  tftState.fillScreen(GC9A01A_BLACK);
  tftState.fillCircle(120, 120, 85, color);

  tftState.setTextColor(GC9A01A_BLACK);
  tftState.setTextSize(3);
  int x = (state.length() <= 4) ? 85 : 50;
  tftState.setCursor(x, 110);
  tftState.print(state);
}

void showLcd(const String& line1, const String& line2) {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print(line1.substring(0, 16));
  lcd.setCursor(0, 1);
  lcd.print(line2.substring(0, 16));
}

// --- Callback RPC llamado desde python/main.py ---
void update_ui(String state, String line1, String line2) {
  drawAgentState(state);
  showLcd(line1, line2);
}

void setup() {
  // 1. Aislar ambos CS antes de iniciar SPI
  pinMode(CPU_CS, OUTPUT);
  pinMode(ST_CS, OUTPUT);
  digitalWrite(CPU_CS, HIGH);
  digitalWrite(ST_CS, HIGH);

  // 2. Configurar botones con resistencia pull-up interna
  pinMode(BTN_ALERT, INPUT_PULLUP);
  pinMode(BTN_HITL, INPUT_PULLUP);

  // 3. Inicializar pantallas GC9A01A a 4 MHz
  tftCpu.begin(4000000);
  tftState.begin(4000000);

  // 4. Inicializar LCD I2C
  lcd.init();
  lcd.backlight();
  showLcd("ITOps Agent", "Ready...");
  drawAgentState("OK");

  // 5. Inicializar Bridge hacia Python (Arduino App Lab)
  Bridge.begin();
  Bridge.provide("update_ui", update_ui);
}

void loop() {
  // 1. Leer potenciómetro y actualizar solo si cambió al menos 2%
  int raw = analogRead(POT_PIN);
  int disk = map(raw, 0, 1023, 0, 100);

  if (abs(disk - lastCpu) >= 2) {
    lastCpu = disk;
    drawCpuGauge(disk);
  }

  // 2. Botón 1 (D2): Disparar alerta hacia Python / Agente
  if (digitalRead(BTN_ALERT) == LOW && (millis() - lastBtnTime > DEBOUNCE_MS)) {
    lastBtnTime = millis();
    drawAgentState("THINKING");
    showLcd("Alert CPU:" + String(disk) + "%", "Calling agent...");
    Bridge.call("trigger_alert", disk);
  }

  // 3. Botón 2 (D3): Confirmación HITL
  if (digitalRead(BTN_HITL) == LOW && (millis() - lastBtnTime > DEBOUNCE_MS)) {
    lastBtnTime = millis();
    drawAgentState("OK");
    showLcd("HITL Approved", "Executing...");
    Bridge.call("approve_action", 1);
  }

  delay(50);
}