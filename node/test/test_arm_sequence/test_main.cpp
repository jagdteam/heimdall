// Host-side tests for ArmSequence (run with: pio test -e native).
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

// A short press while idle starts the arming and shows the phase.
void test_short_press_starts_arming() {
  ArmSequence seq;
  TEST_ASSERT_EQUAL(ArmEvent::ArmingStarted, seq.onButton(ButtonEvent::ShortPress, 0));
  TEST_ASSERT_EQUAL(ArmPhase::Settling, seq.phase());
}

// A short press during ARMING is ignored and does not restart the sequence.
void test_short_press_during_arming_is_ignored() {
  ArmSequence seq;
  seq.onButton(ButtonEvent::ShortPress, 0);
  TEST_ASSERT_EQUAL(ArmEvent::None, seq.onButton(ButtonEvent::ShortPress, 500));
  TEST_ASSERT_EQUAL(ArmPhase::Settling, seq.phase());
  seq.onSample(true, 0, 0, kRestZ, false, kArmSettleMs);  // settle time counts from the first press
  TEST_ASSERT_EQUAL(ArmPhase::Averaging, seq.phase());
  TEST_ASSERT_EQUAL(ArmEvent::None, seq.onButton(ButtonEvent::ShortPress, 1100));
  TEST_ASSERT_EQUAL(ArmPhase::Averaging, seq.phase());
}

// A hold cancels the ARMING and disarms.
void test_hold_cancels_arming_and_disarms() {
  ArmSequence seq;
  seq.onButton(ButtonEvent::ShortPress, 0);
  TEST_ASSERT_EQUAL(ArmEvent::Disarmed, seq.onButton(ButtonEvent::LongHold, 200));
  TEST_ASSERT_EQUAL(ArmPhase::Idle, seq.phase());
  TEST_ASSERT_FALSE(seq.record().armed);
  TEST_ASSERT_FALSE(seq.record().tamper);
}

// A hold on an armed, tampered node disarms and clears tamper.
void test_hold_disarms_and_clears_tamper() {
  ArmRecord saved;
  saved.armed = true;
  saved.tamper = true;
  ArmSequence seq;
  seq.load(saved);
  TEST_ASSERT_EQUAL(ArmEvent::Disarmed, seq.onButton(ButtonEvent::LongHold, 0));
  TEST_ASSERT_FALSE(seq.record().armed);
  TEST_ASSERT_FALSE(seq.record().tamper);
}

// The arm sequence gives Armed after the settle time and 25 samples, with the mean as reference.
void test_arm_sequence_gives_armed() {
  ArmSequence seq;
  seq.onButton(ButtonEvent::ShortPress, 0);
  TEST_ASSERT_EQUAL(ArmEvent::None, seq.onSample(true, 0, 0, kRestZ, false, kArmSettleMs - 1));
  TEST_ASSERT_EQUAL(ArmPhase::Settling, seq.phase());
  seq.onSample(true, 0, 0, kRestZ, false, kArmSettleMs);
  TEST_ASSERT_EQUAL(ArmPhase::Averaging, seq.phase());
  uint32_t t = kArmSettleMs;
  for (int i = 0; i < kArmAverageSamples - 1; ++i) {
    t += 20;
    TEST_ASSERT_EQUAL(ArmEvent::None, seq.onSample(true, 0, 0, kRestZ, false, t));
  }
  TEST_ASSERT_EQUAL(ArmEvent::Armed, seq.onSample(true, 0, 0, kRestZ, false, t + 20));
  TEST_ASSERT_EQUAL(ArmPhase::Idle, seq.phase());
  TEST_ASSERT_TRUE(seq.record().armed);
  TEST_ASSERT_FALSE(seq.record().tamper);
  TEST_ASSERT_EQUAL_FLOAT(kRestZ, seq.record().refZ);
}

// Arming a second time gives Rearmed and clears tamper.
void test_second_arm_gives_rearmed() {
  ArmSequence seq;
  uint32_t t;
  TEST_ASSERT_EQUAL(ArmEvent::Armed, armSequence(seq, 0, t));
  seq.markTamper();
  TEST_ASSERT_EQUAL(ArmEvent::Rearmed, armSequence(seq, t + 100, t));
  TEST_ASSERT_FALSE(seq.record().tamper);
}

// With no usable sample the arming fails and the old record is kept.
void test_no_ok_sample_fails_arming() {
  ArmSequence seq;
  uint32_t t;
  armSequence(seq, 0, t);
  seq.onButton(ButtonEvent::ShortPress, t + 100);
  t += 100 + kArmSettleMs;
  seq.onSample(false, 0, 0, 0, false, t);
  ArmEvent last = ArmEvent::None;
  for (int i = 0; i < kArmAverageSamples; ++i) {
    t += 20;
    last = seq.onSample(false, 0, 0, 0, false, t);
  }
  TEST_ASSERT_EQUAL(ArmEvent::ArmFailed, last);
  TEST_ASSERT_EQUAL(ArmPhase::Idle, seq.phase());
  TEST_ASSERT_TRUE(seq.record().armed);
  TEST_ASSERT_EQUAL_FLOAT(kRestZ, seq.record().refZ);
}

// Re-arming resets the TamperDetector: a tilt count from before does not carry over.
void test_rearm_resets_the_tilt_count() {
  ArmSequence seq;
  uint32_t t;
  makeArmed(seq, t);
  for (int i = 0; i < kTiltHoldSamples - 1; ++i) {
    t += 20;
    TEST_ASSERT_EQUAL(ArmEvent::None, seq.onSample(true, kTiltX, 0, kTiltZ, false, t));
  }
  armSequence(seq, t + 20, t);
  t += 20;
  TEST_ASSERT_EQUAL(ArmEvent::None, seq.onSample(true, kTiltX, 0, kTiltZ, false, t));
  TEST_ASSERT_FALSE(seq.record().tamper);
}

// A tilt that lasts trips Tampered, and the angle and jolt that tripped are kept.
void test_lasting_tilt_trips_tamper() {
  ArmSequence seq;
  uint32_t t;
  makeArmed(seq, t);
  ArmEvent last = ArmEvent::None;
  for (int i = 0; i < kTiltHoldSamples; ++i) {
    t += 20;
    last = seq.onSample(true, kTiltX, 0, kTiltZ, false, t);
  }
  TEST_ASSERT_EQUAL(ArmEvent::Tampered, last);
  TEST_ASSERT_TRUE(seq.record().tamper);
  TEST_ASSERT_TRUE(seq.lastAngleDeg() > kTamperTiltDegrees);
  TEST_ASSERT_FALSE(isnan(seq.lastJoltG()));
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
  RUN_TEST(test_short_press_starts_arming);
  RUN_TEST(test_short_press_during_arming_is_ignored);
  RUN_TEST(test_hold_cancels_arming_and_disarms);
  RUN_TEST(test_hold_disarms_and_clears_tamper);
  RUN_TEST(test_arm_sequence_gives_armed);
  RUN_TEST(test_second_arm_gives_rearmed);
  RUN_TEST(test_no_ok_sample_fails_arming);
  RUN_TEST(test_rearm_resets_the_tilt_count);
  RUN_TEST(test_lasting_tilt_trips_tamper);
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
