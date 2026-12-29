// Rejeu du jeu de test sur l'ESP32 simulé (cahier des charges, annexe F.6).
// Projet Wokwi séparé : sketch.ino + diagram.json + model.h + test_data.h.
// model.h et test_data.h sont générés par cloud/notebooks/05_TinyML_Distillation.ipynb.
#include <Arduino.h>
#include "model.h"
#include "test_data.h"

Eloquent::ML::Port::RandomForest clf;

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("===== TinyML : rejeu du jeu de test =====");

  int same_as_pc = 0, tp = 0, fp = 0, fn = 0, tn = 0;
  uint32_t total_us = 0;
  double sum_sq_us = 0;  // pour l'écart-type

  for (int i = 0; i < NS; i++) {
    float x[NF];
    memcpy_P(x, X_TEST[i], sizeof(x));

    uint32_t t0 = micros();
    int pred = clf.predict(x);  // 0 = normal, 1 = panne
    uint32_t dt = micros() - t0;
    total_us += dt;
    sum_sq_us += (double)dt * dt;

    int truth = pgm_read_byte(&Y_TEST[i]);
    same_as_pc += (pred == pgm_read_byte(&Y_PC[i]));
    if (pred == 1 && truth == 1) tp++;
    else if (pred == 1 && truth == 0) fp++;
    else if (pred == 0 && truth == 1) fn++;
    else tn++;
  }

  float recall = tp + fn ? (float)tp / (tp + fn) : 0;
  float precision = tp + fp ? (float)tp / (tp + fp) : 0;
  float f1 = precision + recall ? 2 * precision * recall / (precision + recall) : 0;

  Serial.printf("Echantillons            : %d\n", NS);
  Serial.printf("Coherence PC / ESP32    : %d / %d identiques\n", same_as_pc, NS);
  Serial.printf("Pannes detectees (TP)   : %d\n", tp);
  Serial.printf("Pannes ratees (FN)      : %d\n", fn);
  Serial.printf("Fausses alertes (FP)    : %d\n", fp);
  Serial.printf("Recall %.3f | Precision %.3f | F1 %.3f\n", recall, precision, f1);
  double mean_us = (double)total_us / NS;
  double sd_us = sqrt(fmax(0.0, (sum_sq_us - NS * mean_us * mean_us) / (NS - 1)));
  Serial.printf("Temps d'inference moyen : %.2f us [I] indicatif (simulateur)\n", mean_us);
  Serial.printf("Ecart-type              : %.2f us (N = %d)\n", sd_us, NS);
  Serial.printf("Tas libre               : %u octets\n", ESP.getFreeHeap());
}

void loop() {
  delay(1000);
}
