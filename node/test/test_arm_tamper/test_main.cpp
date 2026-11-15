// Host-side tests for ArmSequence boot check, button pause and lost sensor (run with: pio test -e native).
#include <math.h>
#include <stdint.h>
#include <unity.h>

#include "arm_sequence.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// Gravity as the board reads it at rest, and the same reading tilted about 20 degrees.
static const float kRestZ = 9.8f;
static const float kTiltX = 3.35f;
static const float kTiltZ = 9.2f;

// Runs a full arm sequence from a short press at startMs on a board at rest.
// Returns the event of the last sample, and leaves the time of that sample in endMs.
static ArmEvent armSequence(ArmSequence& seq, uint32_t startMs, uint32_t& endMs) {
  seq.onButton(ButtonEvent::ShortPress, startMs);
  uint32_t t = startMs + kArmSettleMs;
  seq.onSample(true, 0, 0, kRestZ, false, t);
  ArmEvent last = ArmEvent::None;
  for (int i = 0; i < kArmAverageSamples; ++i) {
    t += 20;
    last = seq.onSample(true, 0, 0, kRestZ, false, t);
  }
  endMs = t;
  return last;
}

// Arms the sequence on a board at rest, with the last sample time in endMs.
static void makeArmed(ArmSequence& seq, uint32_t& endMs) {
  armSequence(seq, 0, endMs);
}

// Boot check: a board moved while off gives Tampered.
void test_boot_check_moved_gives_tampered() {
  ArmRecord saved;
  saved.armed = true;
  saved.refZ = kRestZ;
  ArmSequence seq;
  seq.load(saved);
  for (int i = 0; i < kArmAverageSamples; ++i) {
    seq.addBootSample(true, kTiltX, 0, kTiltZ);
  }
  TEST_ASSERT_EQUAL(ArmEvent::Tampered, seq.finishBootCheck());
  TEST_ASSERT_TRUE(seq.record().tamper);
  TEST_ASSERT_TRUE(seq.lastAngleDeg() > kTamperTiltDegrees);
}

// Boot check: a board where it was left gives None.
void test_boot_check_not_moved_gives_none() {
  ArmRecord saved;
  saved.armed = true;
  saved.refZ = kRestZ;
  ArmSequence seq;
  seq.load(saved);
  for (int i = 0; i < kArmAverageSamples; ++i) {
    seq.addBootSample(true, 0, 0, kRestZ);
  }
  TEST_ASSERT_EQUAL(ArmEvent::None, seq.finishBootCheck());
  TEST_ASSERT_FALSE(seq.record().tamper);
}

// Boot check: a saved tamper skips the check, even for a board that was moved.
void test_boot_check_saved_tamper_is_not_checked() {
  ArmRecord saved;
  saved.armed = true;
  saved.tamper = true;
  saved.refZ = kRestZ;
  ArmSequence seq;
  seq.load(saved);
  for (int i = 0; i < kArmAverageSamples; ++i) {
    seq.addBootSample(true, kTiltX, 0, kTiltZ);
  }
  TEST_ASSERT_EQUAL(ArmEvent::None, seq.finishBootCheck());
}

// Boot check: a node that is not armed has nothing to check.
void test_boot_check_unarmed_gives_none() {
  ArmSequence seq;
  for (int i = 0; i < kArmAverageSamples; ++i) {
    seq.addBootSample(true, kTiltX, 0, kTiltZ);
  }
  TEST_ASSERT_EQUAL(ArmEvent::None, seq.finishBootCheck());
}

// Boot check: an armed node with no ok sample reports the check as skipped.
void test_boot_check_without_samples_is_skipped() {
  ArmRecord saved;
  saved.armed = true;
  saved.refZ = kRestZ;
  ArmSequence seq;
  seq.load(saved);
  for (int i = 0; i < kArmAverageSamples; ++i) {
    seq.addBootSample(false, 0, 0, 0);
  }
  TEST_ASSERT_EQUAL(ArmEvent::BootCheckSkipped, seq.finishBootCheck());
  TEST_ASSERT_FALSE(seq.record().tamper);
}

// Point 1: a 1.8 g jolt while the button is down never trips; the same sample released does.
void test_button_down_pauses_the_tamper_check() {
  ArmSequence seq;
  uint32_t t;
  makeArmed(seq, t);
  for (int i = 0; i < 10; ++i) {
    t += 20;
    TEST_ASSERT_EQUAL(ArmEvent::None, seq.onSample(true, 0, 0, kRestZ * 2.8f, true, t));
  }
  TEST_ASSERT_FALSE(seq.record().tamper);
  t += 20;
  TEST_ASSERT_EQUAL(ArmEvent::Tampered, seq.onSample(true, 0, 0, kRestZ * 2.8f, false, t));
  TEST_ASSERT_TRUE(seq.record().tamper);
}

// Point 1: samples skipped while the button is down leave the failed-read run alone.
void test_button_down_does_not_touch_the_failed_read_run() {
  ArmSequence seq;
  uint32_t t;
  makeArmed(seq, t);
  for (int i = 0; i < kSensorLostSamples - 1; ++i) {
    t += 20;
    seq.onSample(false, 0, 0, 0, false, t);
  }
  t += 20;
  TEST_ASSERT_EQUAL(ArmEvent::None, seq.onSample(false, 0, 0, 0, true, t));
  TEST_ASSERT_EQUAL(ArmEvent::SensorLost, seq.onSample(false, 0, 0, 0, false, t + 20));
}

// Point 3: 24 failed reads then an ok one never trip.
void test_24_failed_reads_then_ok_does_not_trip() {
  ArmSequence seq;
  uint32_t t;
  makeArmed(seq, t);
  for (int i = 0; i < kSensorLostSamples - 1; ++i) {
    t += 20;
    TEST_ASSERT_EQUAL(ArmEvent::None, seq.onSample(false, 0, 0, 0, false, t));
  }
  t += 20;
  TEST_ASSERT_EQUAL(ArmEvent::None, seq.onSample(true, 0, 0, kRestZ, false, t));
  t += 20;
  TEST_ASSERT_EQUAL(ArmEvent::None, seq.onSample(false, 0, 0, 0, false, t));  // the run starts over
  TEST_ASSERT_FALSE(seq.record().tamper);
}

// Point 3: 25 failed reads in a row trip SensorLost and set tamper.
void test_25_failed_reads_trip_sensor_lost() {
  ArmSequence seq;
  uint32_t t;
  makeArmed(seq, t);
  ArmEvent last = ArmEvent::None;
  for (int i = 0; i < kSensorLostSamples; ++i) {
    t += 20;
    last = seq.onSample(false, 0, 0, 0, false, t);
  }
  TEST_ASSERT_EQUAL(ArmEvent::SensorLost, last);
  TEST_ASSERT_TRUE(seq.record().tamper);
  t += 20;
  TEST_ASSERT_EQUAL(ArmEvent::None, seq.onSample(false, 0, 0, 0, false, t));  // only once
}

// Point 3: failed reads while not armed give nothing.
void test_failed_reads_while_unarmed_give_none() {
  ArmSequence seq;
  for (int i = 0; i < kSensorLostSamples * 2; ++i) {
    TEST_ASSERT_EQUAL(ArmEvent::None, seq.onSample(false, 0, 0, 0, false, i * 20));
  }
  TEST_ASSERT_FALSE(seq.record().tamper);
}

// markTamper sets tamper in RAM.
void test_mark_tamper_sets_the_flag() {
  ArmSequence seq;
  seq.markTamper();
  TEST_ASSERT_TRUE(seq.record().tamper);
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_boot_check_moved_gives_tampered);
  RUN_TEST(test_boot_check_not_moved_gives_none);
  RUN_TEST(test_boot_check_saved_tamper_is_not_checked);
  RUN_TEST(test_boot_check_unarmed_gives_none);
  RUN_TEST(test_boot_check_without_samples_is_skipped);
  RUN_TEST(test_button_down_pauses_the_tamper_check);
  RUN_TEST(test_button_down_does_not_touch_the_failed_read_run);
  RUN_TEST(test_24_failed_reads_then_ok_does_not_trip);
  RUN_TEST(test_25_failed_reads_trip_sensor_lost);
  RUN_TEST(test_failed_reads_while_unarmed_give_none);
  RUN_TEST(test_mark_tamper_sets_the_flag);
  return UNITY_END();
}
